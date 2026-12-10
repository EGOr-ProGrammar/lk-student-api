export function moscowDate(day) {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Europe/Moscow", year: "numeric", month: "2-digit", day: "2-digit",
  }).format(day);
}

export function moscowInput(iso) {
  if (!iso) return "";
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Europe/Moscow", year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  }).formatToParts(new Date(iso));
  const pick = (type) => parts.find((part) => part.type === type).value;
  return pick("year") + "-" + pick("month") + "-" + pick("day") + "T" + pick("hour") + ":" + pick("minute");
}

export function moscowStamp(value) {
  return value.length === 16 ? value + ":00+03:00" : value;
}

export function formatRange(start, end) {
  if (!start) return "нет";
  return moscowInput(start).replace("T", " ") + " – " + moscowInput(end).slice(11);
}
