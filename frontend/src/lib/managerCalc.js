// Manager Takip — port of "GİRİŞ-ÇIKIŞ SAATLERİ" workbook.
//   ORT (per day)  = ÇIKIŞ + (ÇIKIŞ < GİRİŞ) − GİRİŞ     → overnight shifts add 24h
//   TOTAL          = SUM(ORT)
//   ÇALŞ.GÜN       = COUNTIF(ÇIKIŞ, "<>")                → days with an exit time
//   ORT (monthly)  = TOTAL / ÇALŞ.GÜN

export const TR_MONTHS = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran",
  "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"];
export const TR_DAYS = ["Paz", "Pzt", "Sal", "Çar", "Per", "Cum", "Cmt"];

export const daysInMonth = (month) => {
  const [y, m] = month.split("-").map(Number);
  return new Date(y, m, 0).getDate();
};

export const dayKey = (d) => String(d).padStart(2, "0");

const toMin = (hhmm) => {
  if (!hhmm || !/^\d{2}:\d{2}$/.test(hhmm)) return null;
  const [h, m] = hhmm.split(":").map(Number);
  return h * 60 + m;
};

export const shiftMinutes = (entry) => {
  if (!entry) return 0;
  const s = toMin(entry.in), e = toMin(entry.out);
  if (s === null || e === null) return 0;
  return e - s + (e < s ? 1440 : 0);
};

export const managerSummary = (entries, month) => {
  const n = daysInMonth(month);
  let total = 0, days = 0;
  const daily = [];
  for (let d = 1; d <= n; d++) {
    const e = entries?.[dayKey(d)];
    const mins = shiftMinutes(e);
    total += mins;
    if (e?.out) days += 1;
    daily.push({ day: d, mins, hours: +(mins / 60).toFixed(2) });
  }
  return { total, days, avg: days ? total / days : 0, daily };
};

// "[h]:mm" — hours may exceed 24 (monthly totals)
export const fmtHM = (mins) => {
  const t = Math.round(Number(mins || 0));
  return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, "0")}`;
};

// "hh:mm" — single shift
export const fmtShift = (mins) => {
  const t = Math.round(Number(mins || 0));
  return `${String(Math.floor(t / 60)).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`;
};
