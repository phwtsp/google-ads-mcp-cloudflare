import { AppError } from "../errors";

export type DatePreset =
  | "TODAY"
  | "YESTERDAY"
  | "LAST_7_DAYS"
  | "LAST_14_DAYS"
  | "LAST_30_DAYS"
  | "THIS_MONTH"
  | "LAST_MONTH"
  | "THIS_WEEK_MON_TODAY"
  | "LAST_WEEK_MON_SUN";

export type DateRangeInput =
  | { preset: DatePreset; lastDays?: never; startDate?: never; endDate?: never }
  | { lastDays: number; preset?: never; startDate?: never; endDate?: never }
  | { startDate: string; endDate: string; preset?: never; lastDays?: never };

export interface ResolvedDateRange {
  clause: string;
  startDate: string;
  endDate: string;
  label: string;
}

const ISO_DATE_PATTERN = /^\d{4}-\d{2}-\d{2}$/;
const DIRECT_PRESETS = new Set<DatePreset>([
  "TODAY",
  "YESTERDAY",
  "LAST_7_DAYS",
  "LAST_14_DAYS",
  "LAST_30_DAYS",
  "THIS_MONTH",
  "LAST_MONTH",
  "THIS_WEEK_MON_TODAY",
  "LAST_WEEK_MON_SUN",
]);

function formatDate(date: Date): string {
  return date.toISOString().slice(0, 10);
}

function parseDate(value: string): Date {
  if (!ISO_DATE_PATTERN.test(value)) throw new AppError("INVALID_DATE", `Data inválida: ${value}. Use YYYY-MM-DD.`);
  const date = new Date(`${value}T00:00:00.000Z`);
  if (Number.isNaN(date.valueOf()) || formatDate(date) !== value) throw new AppError("INVALID_DATE", `Data inválida: ${value}.`);
  return date;
}

function addDays(date: Date, days: number): Date {
  const result = new Date(date);
  result.setUTCDate(result.getUTCDate() + days);
  return result;
}

function presetBounds(preset: DatePreset, today: Date): [Date, Date] {
  const current = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate()));
  const yesterday = addDays(current, -1);
  if (preset === "TODAY") return [current, current];
  if (preset === "YESTERDAY") return [yesterday, yesterday];
  if (preset.startsWith("LAST_") && preset.endsWith("_DAYS")) {
    const days = Number(preset.split("_")[1]);
    return [addDays(current, -days), yesterday];
  }
  if (preset === "THIS_MONTH") return [new Date(Date.UTC(current.getUTCFullYear(), current.getUTCMonth(), 1)), current];
  if (preset === "LAST_MONTH") {
    return [
      new Date(Date.UTC(current.getUTCFullYear(), current.getUTCMonth() - 1, 1)),
      new Date(Date.UTC(current.getUTCFullYear(), current.getUTCMonth(), 0)),
    ];
  }
  const mondayOffset = (current.getUTCDay() + 6) % 7;
  const thisMonday = addDays(current, -mondayOffset);
  return preset === "THIS_WEEK_MON_TODAY"
    ? [thisMonday, current]
    : [addDays(thisMonday, -7), addDays(thisMonday, -1)];
}

export function resolveDateRange(input: DateRangeInput, now = new Date()): ResolvedDateRange {
  if (input.preset) {
    if (!DIRECT_PRESETS.has(input.preset)) throw new AppError("INVALID_DATE_PRESET", "Preset de data não suportado.");
    const [start, end] = presetBounds(input.preset, now);
    return { clause: `segments.date DURING ${input.preset}`, startDate: formatDate(start), endDate: formatDate(end), label: input.preset };
  }
  if (input.lastDays !== undefined) {
    if (!Number.isInteger(input.lastDays) || input.lastDays < 1 || input.lastDays > 365) {
      throw new AppError("INVALID_LAST_DAYS", "lastDays deve ser um inteiro entre 1 e 365.");
    }
    const end = addDays(now, -1);
    const start = addDays(end, -(input.lastDays - 1));
    const preset = `LAST_${input.lastDays}_DAYS`;
    const clause = [7, 14, 30].includes(input.lastDays)
      ? `segments.date DURING ${preset}`
      : `segments.date BETWEEN '${formatDate(start)}' AND '${formatDate(end)}'`;
    return { clause, startDate: formatDate(start), endDate: formatDate(end), label: preset };
  }
  const start = parseDate(input.startDate);
  const end = parseDate(input.endDate);
  if (start > end) throw new AppError("INVALID_DATE_RANGE", "startDate não pode ser posterior a endDate.");
  if ((end.valueOf() - start.valueOf()) / 86_400_000 > 730) throw new AppError("DATE_RANGE_TOO_LARGE", "O período máximo é de 731 dias.");
  return {
    clause: `segments.date BETWEEN '${input.startDate}' AND '${input.endDate}'`,
    startDate: input.startDate,
    endDate: input.endDate,
    label: `${input.startDate}/${input.endDate}`,
  };
}
