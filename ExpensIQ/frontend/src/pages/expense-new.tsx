import { useRef, useState } from "react";
import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { useNavigate } from "react-router-dom";
import { z } from "zod";
import { Paperclip, AlertCircle } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card, FieldError, Input, Label, Select, Textarea } from "@/components/ui/field";
import { categoryApi, expenseApi } from "@/lib/api";
import { ApiError } from "@/lib/api-client";
import type { PaymentMethod } from "@/lib/types";

const MAX_RECEIPT_BYTES = 10 * 1024 * 1024;
const ACCEPTED_TYPES = ["image/jpeg", "image/png", "application/pdf"];

const CURRENCIES = ["USD", "EUR", "GBP", "CAD", "AUD", "SGD", "INR", "JPY"];

const PAYMENT_METHODS: { value: PaymentMethod; label: string }[] = [
  { value: "corporate_card", label: "Corporate card" },
  { value: "card", label: "Personal card" },
  { value: "cash", label: "Cash" },
  { value: "bank_transfer", label: "Bank transfer" },
  { value: "other", label: "Other" },
];

const amountPattern = /^\d+(\.\d{1,2})?$/;

const schema = z.object({
  title: z.string().min(1, "A short title is required").max(200),
  description: z.string().min(1, "Describe what this expense was for").max(2000),
  business_purpose: z.string().max(500).optional(),
  merchant: z.string().max(200).optional(),
  category_id: z.string().min(1, "Choose a category"),
  amount: z
    .string()
    .min(1, "Amount is required")
    .regex(amountPattern, "Use a number with at most 2 decimal places")
    .refine((value) => Number(value) > 0, "Amount must be greater than zero"),
  currency: z.string().length(3),
  incurred_on: z.string().min(1, "Expense date is required"),
  payment_method: z
    .enum(["card", "corporate_card", "cash", "bank_transfer", "other"])
    .optional(),
});

type FormValues = z.infer<typeof schema>;

function today(): string {
  return new Date().toISOString().slice(0, 10);
}

export function ExpenseNewPage() {
  const navigate = useNavigate();
  const [receipt, setReceipt] = useState<File | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);
  // One key per form instance: a retry after a network error cannot duplicate.
  const idempotencyKey = useRef(crypto.randomUUID());

  const categoriesQuery = useQuery({
    queryKey: ["categories"],
    queryFn: categoryApi.list,
    staleTime: 5 * 60_000,
  });

  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<FormValues>({
    resolver: zodResolver(schema),
    defaultValues: {
      title: "",
      description: "",
      business_purpose: "",
      merchant: "",
      category_id: "",
      amount: "",
      currency: "USD",
      incurred_on: today(),
      payment_method: "corporate_card",
    },
  });

  const onFileChange = (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0] ?? null;
    setFileError(null);

    if (!file) {
      setReceipt(null);
      return;
    }
    if (!ACCEPTED_TYPES.includes(file.type)) {
      setFileError("Receipts must be a JPEG, PNG or PDF file.");
      setReceipt(null);
      return;
    }
    if (file.size > MAX_RECEIPT_BYTES) {
      setFileError("Receipts must be 10 MB or smaller.");
      setReceipt(null);
      return;
    }
    setReceipt(file);
  };

  const onSubmit = handleSubmit(async (values) => {
    setSubmitError(null);
    try {
      const created = await expenseApi.create(
        {
          category_id: values.category_id,
          title: values.title.trim(),
          description: values.description.trim(),
          business_purpose: values.business_purpose?.trim() || undefined,
          merchant: values.merchant?.trim() || undefined,
          payment_method: values.payment_method,
          amount: values.amount,
          currency: values.currency,
          incurred_on: values.incurred_on,
        },
        idempotencyKey.current,
      );

      // The expense exists at this point; a failed upload is reported, not hidden.
      if (receipt) {
        // Creation commits in the session cleanup after the response, so an
        // immediate upload can race the persisted row. Retry briefly on the
        // not-found case instead of surfacing a spurious failure.
        let uploadError: unknown = null;
        for (let attempt = 0; attempt < 10; attempt++) {
          try {
            await expenseApi.uploadReceipt(created.expense.id, receipt);
            uploadError = null;
            break;
          } catch (error) {
            const message = error instanceof ApiError ? error.message : "";
            if (message === "Expense not found." && attempt < 9) {
              await new Promise((resolve) => setTimeout(resolve, 100 * (attempt + 1)));
              continue;
            }
            uploadError = error;
            break;
          }
        }
        if (uploadError) {
          setSubmitError(
            uploadError instanceof ApiError
              ? `Expense saved, but the receipt upload failed: ${uploadError.message}`
              : "Expense saved, but the receipt upload failed.",
          );
          return;
        }
      }

      navigate("/expenses", {
        state: { created: created.expense.expense_number },
        replace: true,
      });
    } catch (error) {
      setSubmitError(
        error instanceof ApiError
          ? error.details.length > 0
            ? `${error.message} (${error.details.map((d) => d.field ?? d.issue).join(", ")})`
            : error.message
          : "The expense could not be submitted. Check your connection and try again.",
      );
    }
  });

  return (
    <section className="mx-auto max-w-3xl space-y-6">
      <div>
        <h2 className="text-xl font-semibold tracking-tight">Submit an expense</h2>
        <p className="mt-1 text-sm text-muted-foreground">
          Your submission is routed through policy checks before any approval decision.
        </p>
      </div>

      <Card>
        <form className="space-y-6" onSubmit={onSubmit} noValidate>
          {submitError ? (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              <span>{submitError}</span>
            </div>
          ) : null}

          <div className="grid gap-5 sm:grid-cols-2">
            <div className="space-y-2 sm:col-span-2">
              <Label htmlFor="title">Title</Label>
              <Input
                id="title"
                placeholder="Client dinner in Berlin"
                aria-invalid={errors.title ? true : undefined}
                {...register("title")}
              />
              <FieldError>{errors.title?.message}</FieldError>
            </div>

            <div className="space-y-2 sm:col-span-2">
              <Label htmlFor="description">Description</Label>
              <Textarea
                id="description"
                placeholder="What was purchased and why"
                aria-invalid={errors.description ? true : undefined}
                {...register("description")}
              />
              <FieldError>{errors.description?.message}</FieldError>
            </div>

            <div className="space-y-2">
              <Label htmlFor="category_id">Category</Label>
              <Select
                id="category_id"
                aria-invalid={errors.category_id ? true : undefined}
                disabled={categoriesQuery.isPending}
                {...register("category_id")}
              >
                <option value="">
                  {categoriesQuery.isPending ? "Loading categories…" : "Select a category"}
                </option>
                {categoriesQuery.data?.map((category) => (
                  <option key={category.id} value={category.id}>
                    {category.name}
                  </option>
                ))}
              </Select>
              <FieldError>
                {errors.category_id?.message ??
                  (categoriesQuery.isError ? "Categories could not be loaded." : undefined)}
              </FieldError>
            </div>

            <div className="space-y-2">
              <Label htmlFor="incurred_on">Expense date</Label>
              <Input
                id="incurred_on"
                type="date"
                max={today()}
                aria-invalid={errors.incurred_on ? true : undefined}
                {...register("incurred_on")}
              />
              <FieldError>{errors.incurred_on?.message}</FieldError>
            </div>

            <div className="space-y-2">
              <Label htmlFor="amount">Amount</Label>
              <Input
                id="amount"
                inputMode="decimal"
                placeholder="120.50"
                aria-invalid={errors.amount ? true : undefined}
                {...register("amount")}
              />
              <FieldError>{errors.amount?.message}</FieldError>
            </div>

            <div className="space-y-2">
              <Label htmlFor="currency">Currency</Label>
              <Select id="currency" {...register("currency")}>
                {CURRENCIES.map((code) => (
                  <option key={code} value={code}>
                    {code}
                  </option>
                ))}
              </Select>
              <FieldError>{errors.currency?.message}</FieldError>
            </div>

            <div className="space-y-2">
              <Label htmlFor="merchant">Merchant</Label>
              <Input id="merchant" placeholder="The Brasserie" {...register("merchant")} />
              <FieldError>{errors.merchant?.message}</FieldError>
            </div>

            <div className="space-y-2">
              <Label htmlFor="payment_method">Payment method</Label>
              <Select id="payment_method" {...register("payment_method")}>
                {PAYMENT_METHODS.map((method) => (
                  <option key={method.value} value={method.value}>
                    {method.label}
                  </option>
                ))}
              </Select>
              <FieldError>{errors.payment_method?.message}</FieldError>
            </div>

            <div className="space-y-2 sm:col-span-2">
              <Label htmlFor="business_purpose">Business purpose</Label>
              <Input
                id="business_purpose"
                placeholder="Close Q4 renewal with Acme"
                {...register("business_purpose")}
              />
              <FieldError>{errors.business_purpose?.message}</FieldError>
            </div>

            <div className="space-y-2 sm:col-span-2">
              <Label htmlFor="receipt">Receipt (optional)</Label>
              <label
                htmlFor="receipt"
                className="flex cursor-pointer items-center gap-2 rounded-md border border-dashed border-border px-3 py-3 text-sm text-muted-foreground hover:border-primary/50"
              >
                <Paperclip className="h-4 w-4" aria-hidden="true" />
                <span className="truncate">
                  {receipt ? receipt.name : "Attach a JPEG, PNG or PDF up to 10 MB"}
                </span>
              </label>
              <input
                id="receipt"
                type="file"
                accept=".jpg,.jpeg,.png,.pdf,image/jpeg,image/png,application/pdf"
                className="sr-only"
                onChange={onFileChange}
              />
              <FieldError>{fileError ?? undefined}</FieldError>
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-end gap-3 border-t border-border pt-5">
            <Button
              type="button"
              variant="ghost"
              onClick={() => navigate("/expenses")}
              disabled={isSubmitting}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={isSubmitting}>
              {isSubmitting ? "Submitting…" : "Submit expense"}
            </Button>
          </div>
        </form>
      </Card>
    </section>
  );
}
