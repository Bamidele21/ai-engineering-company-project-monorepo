export interface ChatTime {
  /** Today: `14:02`. Older: `8 Dec`. */
  label: string;
  /** Full date and time for the tooltip. */
  full: string;
  /** ISO string for `<time dateTime>`. */
  iso: string;
}

const TIME_FORMAT = new Intl.DateTimeFormat("en-US", {
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

const DAY_FORMAT = new Intl.DateTimeFormat("en-US", {
  day: "numeric",
  month: "short",
});

const FULL_FORMAT = new Intl.DateTimeFormat("en-US", {
  dateStyle: "medium",
  timeStyle: "short",
});

export function formatChatTime(
  createdAt: number | null,
  now: number = Date.now(),
): ChatTime | null {
  if (createdAt === null || !Number.isFinite(createdAt)) {
    return null;
  }
  const date = new Date(createdAt);
  if (Number.isNaN(date.getTime())) {
    return null;
  }
  const today = new Date(now);
  const sameDay =
    date.getFullYear() === today.getFullYear() &&
    date.getMonth() === today.getMonth() &&
    date.getDate() === today.getDate();

  return {
    label: sameDay ? TIME_FORMAT.format(date) : DAY_FORMAT.format(date),
    full: FULL_FORMAT.format(date),
    iso: date.toISOString(),
  };
}
