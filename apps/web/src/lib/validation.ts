import { z } from "zod";

export const accumulatorSchema = z.object({
  name: z.string().min(1, "Name is required").max(120),
  prediction_ids: z.array(z.string().uuid()).min(1, "Select at least one prediction").max(20)
    .refine((ids) => new Set(ids).size === ids.length, "Duplicate prediction selected"),
  notes: z.string().max(1000).optional(),
});

export const bookingCodeSchema = z.object({
  code: z.string().min(3).max(64).regex(/[a-zA-Z0-9]/, "Must contain letters or numbers"),
  notes: z.string().max(500).optional(),
});

export type AccumulatorForm = z.infer<typeof accumulatorSchema>;
export type BookingCodeForm = z.infer<typeof bookingCodeSchema>;
