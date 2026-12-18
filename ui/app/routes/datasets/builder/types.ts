import { z } from "zod";
import { zodResolver } from "@hookform/resolvers/zod";
import { InferenceFilterSchema } from "~/components/querybuilder/inference-filter-schema";

export const DatasetBuilderFormValuesSchema = z.object({
  dataset: z.string().refine((val) => val !== "builder", {
    message: "Dataset name cannot be 'builder'",
  }),
  type: z.enum(["chat", "json"]),
  function: z.string(),
  variant_name: z.string().optional(),
  episode_id: z
    .string()
    .guid("Must be a valid UUID.")
    .optional()
    .or(z.literal("")),
  search_query: z.string().optional(),
  filters: InferenceFilterSchema.optional(),
  output_source: z.enum(["none", "inference", "demonstration"]),
});

export type DatasetBuilderFormValues = z.infer<
  typeof DatasetBuilderFormValuesSchema
>;

export const DatasetBuilderFormValuesResolver = zodResolver(
  DatasetBuilderFormValuesSchema,
);
