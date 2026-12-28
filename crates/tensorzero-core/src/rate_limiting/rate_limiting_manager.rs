//! Rate limiting manager for coordinating rate limiting operations.
//!
//! The `RateLimitingManager` is the primary interface for rate limiting operations.
//! It wraps a `RateLimitingConfig` and provides methods to consume and return tickets.
//!
//! # Failure behavior
//!
//! This implementation uses **fail-closed** semantics: if rate limiting backend is unavailable
//! (connection error, timeout, etc.), rate limiting operations return errors,
//! which causes the gateway to reject requests. This prevents us sending expensive traffic
//! to LLM providers when the rate limiting backend is down.

use std::collections::HashMap;
use std::sync::Arc;

use tracing::Span;

use super::{
    RateLimitResource, RateLimitResourceUsage, RateLimitedRequest, RateLimitingBackend,
    RateLimitingConfig, ScopeInfo, TicketBorrow, TicketBorrows, nano_cost_to_cost,
};
use crate::db::postgres::PostgresConnectionInfo;
use crate::db::rate_limiting::{ConsumeTicketsRequest, DisabledRateLimitQueries, RateLimitQueries};
use crate::db::valkey::ValkeyConnectionInfo;
use crate::error::{DelayedError, Error, ErrorDetails};

/// Bound the number of atomic attempts before trying each remaining bucket once.
const MAX_OVERRUN_BATCH_ATTEMPTS: usize = 10;

/// Manager for rate limiting operations.
///
/// This is the primary interface for consuming and returning rate limit tickets.
/// It wraps a `RateLimitingConfig` and coordinates all rate limiting operations.
pub struct RateLimitingManager {
    /// The rate limiting configuration
    config: Arc<RateLimitingConfig>,
    /// The database client for rate limiting operations
    client: Arc<dyn RateLimitQueries>,
}

impl std::fmt::Debug for RateLimitingManager {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("RateLimitingManager")
            .field("config", &self.config)
            .field("client", &"<dyn RateLimitQueries>")
            .finish()
    }
}

impl RateLimitingManager {
    /// Create a new RateLimitingManager with a database client
    pub fn new(config: Arc<RateLimitingConfig>, client: Arc<dyn RateLimitQueries>) -> Self {
        Self { config, client }
    }

    /// Create a new RateLimitingManager by selecting the appropriate backend.
    ///
    /// Backend selection is determined by `config.backend`:
    /// - `Auto`: Valkey if available, otherwise Postgres
    /// - `Postgres`: Force Postgres backend (error if unavailable)
    /// - `Valkey`: Force Valkey backend (error if unavailable)
    ///
    /// If rate limiting rules are configured but no backend is available, returns an error.
    pub fn new_from_connections(
        config: Arc<RateLimitingConfig>,
        valkey_connection_info: &ValkeyConnectionInfo,
        postgres_connection_info: &PostgresConnectionInfo,
    ) -> Result<Self, DelayedError> {
        let valkey_available =
            matches!(valkey_connection_info, ValkeyConnectionInfo::Enabled { .. });

        // Postgres is considered available if it is not disabled.
        // In tests, it matches Mock as well.
        let postgres_available =
            !matches!(postgres_connection_info, PostgresConnectionInfo::Disabled);

        // If the backend is explicitly configured, use it if it is available.
        if config.backend == RateLimitingBackend::Valkey {
            if valkey_available {
                tracing::debug!("Using Valkey for rate limiting");
                return Ok(Self::new(config, Arc::new(valkey_connection_info.clone())));
            }
            return Err(DelayedError::new(ErrorDetails::Config {
                message: "Rate limiting is configured to use Valkey, but Valkey is not available. Please check that the environment variable `TENSORZERO_VALKEY_URL` is set.".to_string(),
            }));
        }

        if config.backend == RateLimitingBackend::Postgres {
            if postgres_available {
                tracing::debug!("Using Postgres for rate limiting");
                return Ok(Self::new(
                    config,
                    Arc::new(postgres_connection_info.clone()),
                ));
            }
            return Err(DelayedError::new(ErrorDetails::Config {
                message: "Rate limiting is configured to use Postgres, but Postgres is not available. Please check the environment variable `TENSORZERO_POSTGRES_URL` is set.".to_string(),
            }));
        }

        // Otherwise, pick Valkey and Postgres in this order.
        if valkey_available {
            tracing::debug!("Using Valkey for rate limiting");
            return Ok(Self::new(config, Arc::new(valkey_connection_info.clone())));
        }
        if postgres_available {
            tracing::debug!("Using Postgres for rate limiting");
            return Ok(Self::new(
                config,
                Arc::new(postgres_connection_info.clone()),
            ));
        }

        // No backend available
        if config.enabled() && !config.rules().is_empty() {
            return Err(DelayedError::new(ErrorDetails::Config {
                message: "Rate limiting is enabled with rules configured, but no backend is available. \
                          Please set either `TENSORZERO_VALKEY_URL` or `TENSORZERO_POSTGRES_URL` environment variable, \
                          or set `rate_limiting.enabled = false`.".to_string(),
            }));
        }
        Ok(Self::new(config, Arc::new(DisabledRateLimitQueries)))
    }

    /// Create a new, dummy RateLimitingManager for unit tests.
    #[cfg(test)]
    pub fn new_dummy() -> Self {
        Self {
            config: Arc::new(RateLimitingConfig::default()),
            client: Arc::new(PostgresConnectionInfo::Disabled),
        }
    }

    /// Returns true if there are no active rate limits.
    /// Used to optimize shutdown (skip operations if nothing to do).
    pub fn is_empty(&self) -> bool {
        self.config.rules.is_empty()
    }

    /// Get the underlying config
    pub fn config(&self) -> &RateLimitingConfig {
        &self.config
    }

    /// Consume tickets for a rate-limited request.
    #[tracing::instrument(skip_all, fields(otel.name = "rate_limiting_consume_tickets", estimated_usage.tokens, estimated_usage.model_inferences, estimated_usage.cost))]
    pub async fn consume_tickets(
        self: &Arc<Self>,
        scope_info: &ScopeInfo,
        rate_limited_request: &impl RateLimitedRequest,
    ) -> Result<TicketBorrows, Error> {
        // We want rate-limiting errors to show up as errors in OpenTelemetry,
        // even though they only get logged as warnings to the console.
        self.consume_tickets_inner(scope_info, rate_limited_request)
            .await
            .inspect_err(|e| e.ensure_otel_span_errored(&Span::current()))
    }

    async fn consume_tickets_inner(
        self: &Arc<Self>,
        scope_info: &ScopeInfo,
        rate_limited_request: &impl RateLimitedRequest,
    ) -> Result<TicketBorrows, Error> {
        let span = Span::current();
        scope_info.apply_otel_span_attributes(&span);
        let limits = self.config.get_active_limits(scope_info);
        if limits.is_empty() {
            return Ok(TicketBorrows::empty(Arc::clone(self)));
        }

        let rate_limited_resources = self.config.get_rate_limited_resources(scope_info);
        let rate_limit_resource_requests =
            rate_limited_request.estimated_resource_usage(&rate_limited_resources, &self.config)?;

        if let Some(tokens) = rate_limit_resource_requests.tokens {
            span.record("estimated_usage.tokens", tokens as i64);
        }
        if let Some(model_inferences) = rate_limit_resource_requests.model_inferences {
            span.record("estimated_usage.model_inferences", model_inferences as i64);
        }
        if let Some(nano_cost) = rate_limit_resource_requests.nano_cost {
            span.record("estimated_usage.cost", nano_cost_to_cost(nano_cost));
        }

        // Consume tickets directly from the database
        let ticket_requests: Result<Vec<ConsumeTicketsRequest>, Error> = limits
            .iter()
            .map(|limit| limit.get_consume_tickets_request(&rate_limit_resource_requests))
            .collect();
        let ticket_requests = ticket_requests?;

        let receipts = self.client.consume_tickets(&ticket_requests).await?;

        TicketBorrows::new(Arc::clone(self), receipts, limits, ticket_requests)
    }

    /// Return tickets based on actual resource usage.
    #[tracing::instrument(skip_all, fields(otel.name = "rate_limiting_return_tickets", actual_usage.tokens, actual_usage.model_inferences, actual_usage.cost, underestimate))]
    pub async fn return_tickets(
        &self,
        ticket_borrows: TicketBorrows,
        actual_usage: RateLimitResourceUsage,
    ) -> Result<(), Error> {
        // We want rate-limiting errors to show up as errors in OpenTelemetry,
        // even though they only get logged as warnings to the console.
        self.return_tickets_inner(ticket_borrows, actual_usage)
            .await
            .inspect_err(|e| e.ensure_otel_span_errored(&Span::current()))
    }

    async fn return_tickets_inner(
        &self,
        ticket_borrows: TicketBorrows,
        actual_usage: RateLimitResourceUsage,
    ) -> Result<(), Error> {
        let span = Span::current();
        // We cast the usage values to i64 so that they are reported as integers in OpenTelemetry (rather than strings)
        match actual_usage {
            RateLimitResourceUsage::Exact {
                tokens,
                model_inferences,
                nano_cost,
            } => {
                span.record("actual_usage.tokens", tokens as i64);
                span.record("actual_usage.model_inferences", model_inferences as i64);
                if let Some(nano_cost) = nano_cost {
                    span.record("actual_usage.cost", nano_cost_to_cost(nano_cost));
                }
                span.record("underestimate", false);
            }
            RateLimitResourceUsage::UnderEstimate {
                tokens,
                model_inferences,
                nano_cost,
            } => {
                span.record("actual_usage.tokens", tokens as i64);
                span.record("actual_usage.model_inferences", model_inferences as i64);
                if let Some(nano_cost) = nano_cost {
                    span.record("actual_usage.cost", nano_cost_to_cost(nano_cost));
                }
                span.record("underestimate", true);
            }
        }

        let mut requests = Vec::new();
        let mut returns = Vec::new();

        for borrow in ticket_borrows.borrows() {
            let TicketBorrow {
                receipt,
                active_limit,
            } = borrow;

            // Extract the actual value - we'll check 'Exact/UnderEstimate' further on
            let actual_usage_this_request = match active_limit.limit.resource {
                RateLimitResource::ModelInference => match actual_usage {
                    RateLimitResourceUsage::Exact {
                        model_inferences, ..
                    }
                    | RateLimitResourceUsage::UnderEstimate {
                        model_inferences, ..
                    } => model_inferences,
                },
                RateLimitResource::Token => match actual_usage {
                    RateLimitResourceUsage::Exact { tokens, .. }
                    | RateLimitResourceUsage::UnderEstimate { tokens, .. } => tokens,
                },
                RateLimitResource::Cost => {
                    let nano_cost = match actual_usage {
                        RateLimitResourceUsage::Exact { nano_cost, .. }
                        | RateLimitResourceUsage::UnderEstimate { nano_cost, .. } => nano_cost,
                    };
                    match nano_cost {
                        Some(c) => c,
                        None => {
                            // When actual cost is unknown, skip the refund entirely.
                            // We already consumed `default_cost` tickets up front, and without
                            // knowing the real cost we can't make a meaningful adjustment.
                            tracing::warn!(
                                "Cost rate limiting is active but actual cost is not available. \
                                 Skipping cost ticket adjustment. Configure cost on your model \
                                 providers for accurate cost rate limiting."
                            );
                            continue;
                        }
                    }
                }
            };

            match actual_usage_this_request.cmp(&receipt.tickets_consumed) {
                std::cmp::Ordering::Greater => {
                    // Actual usage exceeds borrowed, add the difference to requests and log a warning
                    tracing::warn!(
                        "Actual usage exceeds borrowed for {:?}: {} estimated and {actual_usage_this_request} used",
                        active_limit.limit.resource,
                        receipt.tickets_consumed
                    );
                    let difference = actual_usage_this_request - receipt.tickets_consumed;
                    requests.push(active_limit.get_consume_tickets_request_for_return(difference)?);
                }
                std::cmp::Ordering::Less => {
                    match actual_usage {
                        RateLimitResourceUsage::Exact { .. } => {
                            // Borrowed exceeds actual usage, add the difference to returns
                            let difference = receipt.tickets_consumed - actual_usage_this_request;
                            returns.push(active_limit.get_return_tickets_request(difference)?);
                        }
                        RateLimitResourceUsage::UnderEstimate { .. } => {
                            // If our returned usage is only an estimate, then don't return any tickets,
                            // even if it looks like we over-borrowed.
                        }
                    }
                }
                std::cmp::Ordering::Equal => (),
            };
        }

        let (consume_result, return_result) = tokio::join!(
            self.consume_overrun(requests),
            self.client.return_tickets(returns)
        );

        consume_result?;
        return_result?;

        Ok(())
    }

    /// Consumes the usage above what was borrowed. The provider has already served the request,
    /// so a bucket that cannot cover the whole amount gives what it has left. A single
    /// `consume_tickets` call would consume nothing from any bucket in that case.
    async fn consume_overrun(&self, mut requests: Vec<ConsumeTicketsRequest>) -> Result<(), Error> {
        for _ in 0..MAX_OVERRUN_BATCH_ATTEMPTS {
            if self.try_consume_overrun(&mut requests).await? {
                return Ok(());
            }
            requests.retain(|request| request.requested > 0);
        }

        // Every batch was denied without consuming anything. Try each bucket once,
        // keeping the first error while still charging the other, independent keys.
        let mut first_error = None;
        for request in &mut requests {
            let error = match self
                .try_consume_overrun(std::slice::from_mut(request))
                .await
            {
                Ok(true) => continue,
                Ok(false) => Error::new(ErrorDetails::Inference {
                    message: "Could not charge usage above the estimate because concurrent \
                              requests kept changing the rate limit balance"
                        .to_owned(),
                }),
                Err(error) => error,
            };
            first_error.get_or_insert(error);
        }
        first_error.map_or(Ok(()), Err)
    }

    /// Returns false only after a confirmed atomic denial, with each request capped
    /// at its reported balance. Never replay a charge whose outcome is unknown.
    async fn try_consume_overrun(
        &self,
        requests: &mut [ConsumeTicketsRequest],
    ) -> Result<bool, Error> {
        if requests.is_empty() {
            return Ok(true);
        }
        let receipts = self.client.consume_tickets(requests).await?;
        let invalid_receipts = || {
            Error::new(ErrorDetails::Inference {
                message: "Inconsistent receipts for usage above the rate limit estimate".to_owned(),
            })
        };
        if receipts.len() != requests.len() {
            return Err(invalid_receipts());
        }
        let success = receipts.iter().all(|receipt| receipt.success);
        let mut by_key: HashMap<_, _> = receipts.iter().map(|r| (&r.key, r)).collect();
        let mut reduced = false;
        for request in &mut *requests {
            let receipt = by_key.remove(&request.key).ok_or_else(invalid_receipts)?;
            let expected = if success { request.requested } else { 0 };
            if receipt.success != success || receipt.tickets_consumed != expected {
                return Err(invalid_receipts());
            }
            if !success && request.requested > receipt.tickets_remaining {
                request.requested = receipt.tickets_remaining;
                reduced = true;
            }
        }
        if !success && !reduced {
            return Err(invalid_receipts());
        }
        Ok(success || requests.iter().all(|request| request.requested == 0))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::db::postgres::PostgresConnectionInfo;
    use crate::db::{ConsumeTicketsReceipt, MockRateLimitQueries, ReturnTicketsReceipt};
    use crate::rate_limiting::{
        ActiveRateLimitKey, EstimatedRateLimitResourceUsage, RateLimit, RateLimitInterval,
        RateLimitingConfigPriority, RateLimitingConfigRule, RateLimitingConfigScopes,
    };
    use googletest::{expect_that, gtest, matchers::eq};
    use std::collections::BTreeMap;

    fn make_token_limit(capacity: u64) -> Arc<RateLimit> {
        Arc::new(RateLimit {
            resource: RateLimitResource::Token,
            interval: RateLimitInterval::Minute,
            capacity,
            refill_rate: 10,
        })
    }

    fn make_scope_info(tags: Vec<(&str, &str)>) -> ScopeInfo {
        let tags_map: HashMap<String, String> = tags
            .into_iter()
            .map(|(k, v)| (k.to_string(), v.to_string()))
            .collect();
        ScopeInfo {
            tags: Arc::new(tags_map),
            api_key_public_id: None,
        }
    }

    #[test]
    fn test_manager_is_empty_with_rules() {
        let rule = RateLimitingConfigRule {
            limits: vec![make_token_limit(100)],
            scope: RateLimitingConfigScopes::new(vec![]).unwrap(),
            priority: RateLimitingConfigPriority::Always,
        };
        let config = Arc::new(RateLimitingConfig {
            rules: vec![rule],
            enabled: true,
            ..Default::default()
        });
        let manager = RateLimitingManager::new(config, Arc::new(PostgresConnectionInfo::Disabled));

        assert!(
            !manager.is_empty(),
            "Manager with rules should not be empty"
        );
    }

    // Tests for consume_tickets and return_tickets with mock client

    struct MockRateLimitedRequest {
        tokens: u64,
        model_inferences: u64,
    }

    impl RateLimitedRequest for MockRateLimitedRequest {
        fn estimated_resource_usage(
            &self,
            resources: &[RateLimitResource],
            rate_limiting_config: &RateLimitingConfig,
        ) -> Result<EstimatedRateLimitResourceUsage, Error> {
            let nano_cost = if resources.contains(&RateLimitResource::Cost) {
                Some(rate_limiting_config.default_nano_cost)
            } else {
                None
            };
            Ok(EstimatedRateLimitResourceUsage {
                tokens: Some(self.tokens),
                model_inferences: Some(self.model_inferences),
                nano_cost,
            })
        }
    }

    /// Create a mock client that returns successful consume_tickets responses.
    fn create_mock_client_success() -> MockRateLimitQueries {
        let mut mock = MockRateLimitQueries::new();
        mock.expect_consume_tickets().returning(|requests| {
            let receipts: Vec<ConsumeTicketsReceipt> = requests
                .iter()
                .map(|r| ConsumeTicketsReceipt {
                    key: r.key.clone(),
                    success: true,
                    tickets_remaining: r.capacity.saturating_sub(r.requested),
                    tickets_consumed: r.requested,
                })
                .collect();
            Box::pin(async move { Ok(receipts) })
        });
        mock.expect_return_tickets().returning(|requests| {
            let receipts: Vec<ReturnTicketsReceipt> = requests
                .iter()
                .map(|r| ReturnTicketsReceipt {
                    key: r.key.clone(),
                    balance: r.returned,
                })
                .collect();
            Box::pin(async move { Ok(receipts) })
        });
        mock
    }

    /// Create a mock client that returns failed consume_tickets responses (rate limit exceeded).
    fn create_mock_client_rate_limited() -> MockRateLimitQueries {
        let mut mock = MockRateLimitQueries::new();
        mock.expect_consume_tickets().returning(|requests| {
            let receipts: Vec<ConsumeTicketsReceipt> = requests
                .iter()
                .map(|r| ConsumeTicketsReceipt {
                    key: r.key.clone(),
                    success: false,
                    tickets_remaining: 0,
                    tickets_consumed: 0,
                })
                .collect();
            Box::pin(async move { Ok(receipts) })
        });
        mock
    }

    #[tokio::test]
    async fn test_consume_tickets_empty_rules() {
        // With empty rules, consume_tickets doesn't call the client
        let mock = MockRateLimitQueries::new();
        let config = Arc::new(RateLimitingConfig::default());
        let manager = Arc::new(RateLimitingManager::new(config, Arc::new(mock)));
        let scope_info = make_scope_info(vec![]);
        let request = MockRateLimitedRequest {
            tokens: 100,
            model_inferences: 1,
        };

        let result = manager.consume_tickets(&scope_info, &request).await;
        assert!(result.is_ok(), "Should succeed with empty rules");
        let borrows = result.unwrap();
        assert!(
            borrows.borrows().is_empty(),
            "Should have no borrows with empty rules"
        );
    }

    #[tokio::test]
    async fn test_consume_tickets_disabled_config() {
        // With disabled config, consume_tickets doesn't call the client
        let mock = MockRateLimitQueries::new();
        let rule = RateLimitingConfigRule {
            limits: vec![make_token_limit(100)],
            scope: RateLimitingConfigScopes::new(vec![]).unwrap(),
            priority: RateLimitingConfigPriority::Always,
        };
        let config = Arc::new(RateLimitingConfig {
            rules: vec![rule],
            enabled: false,
            ..Default::default()
        });
        let manager = Arc::new(RateLimitingManager::new(config, Arc::new(mock)));
        let scope_info = make_scope_info(vec![]);
        let request = MockRateLimitedRequest {
            tokens: 100,
            model_inferences: 1,
        };

        let result = manager.consume_tickets(&scope_info, &request).await;
        assert!(result.is_ok(), "Should succeed with disabled config");
        let borrows = result.unwrap();
        assert!(
            borrows.borrows().is_empty(),
            "Should have no borrows with disabled config"
        );
    }

    #[tokio::test]
    async fn test_consume_tickets_success() {
        let mock = create_mock_client_success();
        let rule = RateLimitingConfigRule {
            limits: vec![make_token_limit(1000)],
            scope: RateLimitingConfigScopes::new(vec![]).unwrap(),
            priority: RateLimitingConfigPriority::Always,
        };
        let config = Arc::new(RateLimitingConfig {
            rules: vec![rule],
            enabled: true,
            ..Default::default()
        });
        let manager = Arc::new(RateLimitingManager::new(config, Arc::new(mock)));
        let scope_info = make_scope_info(vec![]);
        let request = MockRateLimitedRequest {
            tokens: 100,
            model_inferences: 1,
        };

        let result = manager.consume_tickets(&scope_info, &request).await;
        assert!(result.is_ok(), "Should succeed with valid request");
        let borrows = result.unwrap();
        assert_eq!(borrows.borrows().len(), 1, "Should have one borrow");
    }

    #[tokio::test]
    async fn test_consume_tickets_rate_limit_exceeded() {
        let mock = create_mock_client_rate_limited();
        let rule = RateLimitingConfigRule {
            limits: vec![make_token_limit(1000)],
            scope: RateLimitingConfigScopes::new(vec![]).unwrap(),
            priority: RateLimitingConfigPriority::Always,
        };
        let config = Arc::new(RateLimitingConfig {
            rules: vec![rule],
            enabled: true,
            ..Default::default()
        });
        let manager = Arc::new(RateLimitingManager::new(config, Arc::new(mock)));
        let scope_info = make_scope_info(vec![]);
        let request = MockRateLimitedRequest {
            tokens: 100,
            model_inferences: 1,
        };

        let result = manager.consume_tickets(&scope_info, &request).await;
        assert!(result.is_err(), "Should fail when rate limit exceeded");
    }

    #[tokio::test]
    async fn test_return_tickets_exact_usage_equals_estimate() {
        let mock = create_mock_client_success();
        let rule = RateLimitingConfigRule {
            limits: vec![make_token_limit(1000)],
            scope: RateLimitingConfigScopes::new(vec![]).unwrap(),
            priority: RateLimitingConfigPriority::Always,
        };
        let config = Arc::new(RateLimitingConfig {
            rules: vec![rule],
            enabled: true,
            ..Default::default()
        });
        let manager = Arc::new(RateLimitingManager::new(config, Arc::new(mock)));
        let scope_info = make_scope_info(vec![]);
        let request = MockRateLimitedRequest {
            tokens: 100,
            model_inferences: 1,
        };

        let borrows = manager
            .consume_tickets(&scope_info, &request)
            .await
            .unwrap();

        // Return with exact same usage as estimated - no DB calls needed
        let actual_usage = RateLimitResourceUsage::Exact {
            tokens: 100,
            model_inferences: 1,
            nano_cost: None,
        };
        let result = manager.return_tickets(borrows, actual_usage).await;
        assert!(result.is_ok(), "Should succeed when actual equals estimate");
    }

    #[tokio::test]
    async fn test_return_tickets_exact_usage_less_than_estimate() {
        let mock = create_mock_client_success();
        let rule = RateLimitingConfigRule {
            limits: vec![make_token_limit(1000)],
            scope: RateLimitingConfigScopes::new(vec![]).unwrap(),
            priority: RateLimitingConfigPriority::Always,
        };
        let config = Arc::new(RateLimitingConfig {
            rules: vec![rule],
            enabled: true,
            ..Default::default()
        });
        let manager = Arc::new(RateLimitingManager::new(config, Arc::new(mock)));
        let scope_info = make_scope_info(vec![]);
        let request = MockRateLimitedRequest {
            tokens: 100,
            model_inferences: 1,
        };

        let borrows = manager
            .consume_tickets(&scope_info, &request)
            .await
            .unwrap();

        // Return with less usage than estimated (should return tickets)
        let actual_usage = RateLimitResourceUsage::Exact {
            tokens: 50,
            model_inferences: 1,
            nano_cost: None,
        };
        let result = manager.return_tickets(borrows, actual_usage).await;
        assert!(
            result.is_ok(),
            "Should succeed when actual is less than estimate"
        );
    }

    #[tokio::test]
    async fn test_return_tickets_exact_usage_more_than_estimate() {
        let mock = create_mock_client_success();
        let rule = RateLimitingConfigRule {
            limits: vec![make_token_limit(1000)],
            scope: RateLimitingConfigScopes::new(vec![]).unwrap(),
            priority: RateLimitingConfigPriority::Always,
        };
        let config = Arc::new(RateLimitingConfig {
            rules: vec![rule],
            enabled: true,
            ..Default::default()
        });
        let manager = Arc::new(RateLimitingManager::new(config, Arc::new(mock)));
        let scope_info = make_scope_info(vec![]);
        let request = MockRateLimitedRequest {
            tokens: 100,
            model_inferences: 1,
        };

        let borrows = manager
            .consume_tickets(&scope_info, &request)
            .await
            .unwrap();

        // Return with more usage than estimated (should consume additional)
        let actual_usage = RateLimitResourceUsage::Exact {
            tokens: 150,
            model_inferences: 1,
            nano_cost: None,
        };
        let result = manager.return_tickets(borrows, actual_usage).await;
        assert!(
            result.is_ok(),
            "Should succeed when actual exceeds estimate"
        );
    }

    type Balances = Arc<std::sync::Mutex<BTreeMap<String, u64>>>;

    /// A client that keeps balances and follows the contract of `RateLimitQueries`: a call that
    /// one bucket cannot cover consumes nothing from any bucket. After each denial, simulate
    /// a competing request taking tickets only from the bucket that fell short.
    fn track_balances(
        mock: &mut MockRateLimitQueries,
        mut taken_in_between: impl Iterator<Item = u64> + Send + 'static,
    ) -> Balances {
        let balances = Balances::default();
        let shared = balances.clone();
        mock.expect_consume_tickets().returning(move |requests| {
            let mut balances = shared.lock().expect("lock balances");
            // A denial in the first bucket must still produce receipts for all keys.
            for request in requests {
                balances
                    .entry(request.key.0.clone())
                    .or_insert(request.capacity);
            }
            let success = requests.iter().all(|r| r.requested <= balances[&r.key.0]);
            // Postgres does not guarantee that receipts arrive in request order.
            let receipts: Vec<ConsumeTicketsReceipt> = requests
                .iter()
                .rev()
                .map(|r| {
                    let balance = balances.get_mut(&r.key.0).expect("bucket exists");
                    let consumed = if success { r.requested } else { 0 };
                    *balance -= consumed;
                    ConsumeTicketsReceipt {
                        key: r.key.clone(),
                        success,
                        tickets_remaining: *balance,
                        tickets_consumed: consumed,
                    }
                })
                .collect();
            if !success && let Some(taken) = taken_in_between.next() {
                for request in requests {
                    let balance = balances.get_mut(&request.key.0).expect("bucket exists");
                    if *balance < request.requested {
                        *balance = balance.saturating_sub(taken);
                    }
                }
            }
            Box::pin(async move { Ok(receipts) })
        });
        let shared = balances.clone();
        mock.expect_return_tickets().returning(move |requests| {
            let mut balances = shared.lock().unwrap();
            let receipts: Vec<ReturnTicketsReceipt> = requests
                .iter()
                .map(|r| {
                    let balance = balances.entry(r.key.0.clone()).or_insert(r.capacity);
                    *balance = r.capacity.min(*balance + r.returned);
                    ReturnTicketsReceipt {
                        key: r.key.clone(),
                        balance: *balance,
                    }
                })
                .collect();
            Box::pin(async move { Ok(receipts) })
        });
        balances
    }

    /// Borrows 100 tokens and $1.00, reports the actual usage, and gives the balances that are
    /// left: cost first, then tokens.
    async fn balances_after(
        limits: Vec<Arc<RateLimit>>,
        tokens: u64,
        nano_cost: Option<u64>,
        taken_in_between: u64,
    ) -> Vec<u64> {
        let (result, balances) =
            settle_tickets(limits, tokens, nano_cost, std::iter::once(taken_in_between)).await;
        result.expect("ticket adjustment should succeed");
        balances
    }

    async fn settle_tickets(
        limits: Vec<Arc<RateLimit>>,
        tokens: u64,
        nano_cost: Option<u64>,
        taken_in_between: impl Iterator<Item = u64> + Send + 'static,
    ) -> (Result<(), Error>, Vec<u64>) {
        let mut mock = MockRateLimitQueries::new();
        let balances = track_balances(&mut mock, taken_in_between);
        let config = Arc::new(RateLimitingConfig {
            rules: vec![RateLimitingConfigRule {
                limits,
                scope: RateLimitingConfigScopes::new(vec![]).unwrap(),
                priority: RateLimitingConfigPriority::Always,
            }],
            enabled: true,
            default_nano_cost: 1_000_000_000,
            ..Default::default()
        });
        let manager = Arc::new(RateLimitingManager::new(config, Arc::new(mock)));
        let request = MockRateLimitedRequest {
            tokens: 100,
            model_inferences: 1,
        };
        let borrows = manager
            .consume_tickets(&make_scope_info(vec![]), &request)
            .await
            .unwrap();
        let actual_usage = RateLimitResourceUsage::Exact {
            tokens,
            model_inferences: 1,
            nano_cost,
        };
        let result = manager.return_tickets(borrows, actual_usage).await;
        let balances = balances.lock().unwrap();
        (result, balances.values().copied().collect())
    }

    #[gtest]
    #[tokio::test]
    async fn test_return_tickets_overrun_that_fits_is_charged_in_full() {
        let balances = balances_after(vec![make_token_limit(200)], 150, None, 0).await;
        expect_that!(balances, eq(&vec![50]));
    }

    #[gtest]
    #[tokio::test]
    async fn test_return_tickets_overrun_above_the_balance_empties_the_bucket() {
        // 100 of 120 are borrowed and 150 used: 50 more are owed and 20 are left.
        let balances = balances_after(vec![make_token_limit(120)], 150, None, 0).await;
        expect_that!(balances, eq(&vec![0]));
    }

    #[gtest]
    #[tokio::test]
    async fn test_return_tickets_short_bucket_does_not_spare_the_others() {
        // The tokens fall short as above. The cost limit can cover its $2.00 overrun.
        let limits = vec![make_token_limit(120), make_cost_limit(10_000_000_000)];
        let balances = balances_after(limits, 150, Some(3_000_000_000), 0).await;
        expect_that!(balances, eq(&vec![7_000_000_000, 0]));
    }

    #[gtest]
    #[tokio::test]
    async fn test_return_tickets_overrun_is_retried_when_the_balance_moves() {
        // Another request takes 5 of the 20 that are left before the second attempt.
        let balances = balances_after(vec![make_token_limit(120)], 150, None, 5).await;
        expect_that!(balances, eq(&vec![0]));
    }

    #[gtest]
    #[tokio::test]
    async fn test_overrun_charges_both_buckets_after_repeated_denials() {
        // Nine intervening requests leave 11 tokens when the tenth atomic attempt fails.
        let limits = vec![make_token_limit(120), make_cost_limit(10_000_000_000)];
        let (result, balances) =
            settle_tickets(limits, 150, Some(3_000_000_000), [1; 9].into_iter()).await;
        result.expect("the remaining tokens and the full cost overrun can be charged");
        expect_that!(balances, eq(&vec![7_000_000_000, 0]));
    }

    #[gtest]
    #[tokio::test]
    async fn test_overrun_reports_persistent_contention_but_charges_other_buckets() {
        let limits = vec![make_token_limit(120), make_cost_limit(10_000_000_000)];
        let (result, balances) =
            settle_tickets(limits, 150, Some(3_000_000_000), std::iter::repeat(1)).await;
        expect_that!(
            result.is_err(),
            eq(true),
            "the token adjustment is unsettled"
        );
        expect_that!(
            balances[0],
            eq(7_000_000_000),
            "cost should be charged once"
        );
    }

    fn overrun_request(key: &str) -> ConsumeTicketsRequest {
        ConsumeTicketsRequest {
            key: ActiveRateLimitKey::new(key.to_owned()),
            requested: 50,
            capacity: 120,
            refill_amount: 10,
            refill_interval: RateLimitInterval::Minute,
        }
    }

    #[gtest]
    #[tokio::test]
    async fn test_overrun_charges_remaining_buckets_after_single_bucket_error() {
        let mut mock = MockRateLimitQueries::new();
        mock.expect_consume_tickets()
            .withf(|requests| matches!(requests, [r] if r.key.0 == "a"))
            .once()
            .return_once(|_| {
                Box::pin(async {
                    Err(Error::new(ErrorDetails::PostgresConnection {
                        message: "Lost connection while charging the first bucket".to_owned(),
                    }))
                })
            });
        let balances = track_balances(&mut mock, std::iter::repeat(1));
        balances
            .lock()
            .expect("lock balances")
            .insert("a".to_owned(), 20);
        let manager = RateLimitingManager::new(Arc::default(), Arc::new(mock));
        let error = manager
            .consume_overrun(vec![overrun_request("a"), overrun_request("b")])
            .await
            .expect_err("the first bucket's charge is unconfirmed");
        expect_that!(
            matches!(error.get_details(), ErrorDetails::PostgresConnection { .. }),
            eq(true)
        );
        let balances = balances.lock().expect("lock balances");
        expect_that!(
            balances["a"],
            eq(10),
            "the uncertain charge must not be replayed"
        );
        expect_that!(
            balances["b"],
            eq(70),
            "the second bucket should be charged once"
        );
    }

    #[gtest]
    #[tokio::test]
    async fn test_overrun_never_replays_an_ambiguous_charge() {
        let receipt = |key: &str, success, tickets_consumed| ConsumeTicketsReceipt {
            key: ActiveRateLimitKey::new(key.to_owned()),
            success,
            tickets_remaining: 20,
            tickets_consumed,
        };
        for response in [
            Ok(vec![]),
            Ok(vec![receipt("a", false, 0), receipt("a", false, 0)]),
            Ok(vec![receipt("a", false, 0), receipt("b", true, 50)]),
            Ok(vec![receipt("a", false, 0), receipt("b", false, 10)]),
            Ok(vec![receipt("a", true, 50), receipt("b", true, 10)]),
            Err(Error::new(ErrorDetails::PostgresConnection {
                message: "Lost connection while consuming tickets".to_owned(),
            })),
        ] {
            let mut mock = MockRateLimitQueries::new();
            mock.expect_consume_tickets()
                .once()
                .return_once(move |_| Box::pin(async move { response }));
            let manager = RateLimitingManager::new(Arc::default(), Arc::new(mock));
            let result = manager
                .consume_overrun(vec![overrun_request("a"), overrun_request("b")])
                .await;
            expect_that!(result.is_err(), eq(true), "the charge was not confirmed");
        }
    }

    #[tokio::test]
    async fn test_return_tickets_underestimate_no_return() {
        let mock = create_mock_client_success();
        let rule = RateLimitingConfigRule {
            limits: vec![make_token_limit(1000)],
            scope: RateLimitingConfigScopes::new(vec![]).unwrap(),
            priority: RateLimitingConfigPriority::Always,
        };
        let config = Arc::new(RateLimitingConfig {
            rules: vec![rule],
            enabled: true,
            ..Default::default()
        });
        let manager = Arc::new(RateLimitingManager::new(config, Arc::new(mock)));
        let scope_info = make_scope_info(vec![]);
        let request = MockRateLimitedRequest {
            tokens: 100,
            model_inferences: 1,
        };

        let borrows = manager
            .consume_tickets(&scope_info, &request)
            .await
            .unwrap();

        // Return with UnderEstimate - should NOT return tickets even if usage looks lower
        let actual_usage = RateLimitResourceUsage::UnderEstimate {
            tokens: 50,
            model_inferences: 1,
            nano_cost: None,
        };
        let result = manager.return_tickets(borrows, actual_usage).await;
        assert!(result.is_ok(), "Should succeed with underestimate usage");
    }

    fn make_cost_limit(capacity: u64) -> Arc<RateLimit> {
        Arc::new(RateLimit {
            resource: RateLimitResource::Cost,
            interval: RateLimitInterval::Day,
            capacity,
            refill_rate: capacity,
        })
    }

    #[tokio::test]
    async fn test_consume_tickets_with_cost_limit() {
        let mock = create_mock_client_success();
        let rule = RateLimitingConfigRule {
            limits: vec![make_cost_limit(10_000_000_000)], // $10.00
            scope: RateLimitingConfigScopes::new(vec![]).unwrap(),
            priority: RateLimitingConfigPriority::Always,
        };
        let config = Arc::new(RateLimitingConfig {
            rules: vec![rule],
            enabled: true,
            default_nano_cost: 1_000_000_000, // $1.00
            ..Default::default()
        });
        let manager = Arc::new(RateLimitingManager::new(config, Arc::new(mock)));
        let scope_info = make_scope_info(vec![]);
        let request = MockRateLimitedRequest {
            tokens: 100,
            model_inferences: 1,
        };

        let result = manager.consume_tickets(&scope_info, &request).await;
        assert!(
            result.is_ok(),
            "Should succeed with cost limit when within budget"
        );
        let borrows = result.unwrap();
        assert_eq!(
            borrows.borrows().len(),
            1,
            "Should have one borrow for cost limit"
        );
    }

    #[tokio::test]
    async fn test_return_tickets_cost_with_exact_usage() {
        let mock = create_mock_client_success();
        let rule = RateLimitingConfigRule {
            limits: vec![make_cost_limit(10_000_000_000)],
            scope: RateLimitingConfigScopes::new(vec![]).unwrap(),
            priority: RateLimitingConfigPriority::Always,
        };
        let config = Arc::new(RateLimitingConfig {
            rules: vec![rule],
            enabled: true,
            default_nano_cost: 1_000_000_000,
            ..Default::default()
        });
        let manager = Arc::new(RateLimitingManager::new(config, Arc::new(mock)));
        let scope_info = make_scope_info(vec![]);
        let request = MockRateLimitedRequest {
            tokens: 100,
            model_inferences: 1,
        };

        let borrows = manager
            .consume_tickets(&scope_info, &request)
            .await
            .unwrap();

        // Return with exact cost known
        let actual_usage = RateLimitResourceUsage::Exact {
            tokens: 100,
            model_inferences: 1,
            nano_cost: Some(500_000_000), // $0.50 actual cost
        };
        let result = manager.return_tickets(borrows, actual_usage).await;
        assert!(
            result.is_ok(),
            "Should succeed when returning with exact cost"
        );
    }

    #[tokio::test]
    async fn test_return_tickets_cost_unknown_uses_default() {
        let mock = create_mock_client_success();
        let rule = RateLimitingConfigRule {
            limits: vec![make_cost_limit(10_000_000_000)],
            scope: RateLimitingConfigScopes::new(vec![]).unwrap(),
            priority: RateLimitingConfigPriority::Always,
        };
        let config = Arc::new(RateLimitingConfig {
            rules: vec![rule],
            enabled: true,
            default_nano_cost: 1_000_000_000,
            ..Default::default()
        });
        let manager = Arc::new(RateLimitingManager::new(config, Arc::new(mock)));
        let scope_info = make_scope_info(vec![]);
        let request = MockRateLimitedRequest {
            tokens: 100,
            model_inferences: 1,
        };

        let borrows = manager
            .consume_tickets(&scope_info, &request)
            .await
            .unwrap();

        // Return with cost = None (unknown) — should use default_cost
        // Since we estimated default_cost and "returned" default_cost, net adjustment = 0
        let actual_usage = RateLimitResourceUsage::Exact {
            tokens: 100,
            model_inferences: 1,
            nano_cost: None, // Unknown cost
        };
        let result = manager.return_tickets(borrows, actual_usage).await;
        assert!(
            result.is_ok(),
            "Should succeed when cost is unknown (uses default_cost fallback)"
        );
    }

    #[tokio::test]
    async fn test_consume_tickets_combined_cost_and_token_limits() {
        let mock = create_mock_client_success();
        let rule = RateLimitingConfigRule {
            limits: vec![make_cost_limit(10_000_000_000), make_token_limit(1000)],
            scope: RateLimitingConfigScopes::new(vec![]).unwrap(),
            priority: RateLimitingConfigPriority::Always,
        };
        let config = Arc::new(RateLimitingConfig {
            rules: vec![rule],
            enabled: true,
            default_nano_cost: 1_000_000_000,
            ..Default::default()
        });
        let manager = Arc::new(RateLimitingManager::new(config, Arc::new(mock)));
        let scope_info = make_scope_info(vec![]);
        let request = MockRateLimitedRequest {
            tokens: 100,
            model_inferences: 1,
        };

        let result = manager.consume_tickets(&scope_info, &request).await;
        assert!(
            result.is_ok(),
            "Should succeed with combined cost and token limits"
        );
        let borrows = result.unwrap();
        assert_eq!(
            borrows.borrows().len(),
            2,
            "Should have borrows for both cost and token limits"
        );
    }
}
