// Cash count calculation helpers

export const fmt = (n) => Number(n || 0).toLocaleString("tr-TR", { maximumFractionDigits: 0 });
export const fmt0 = (n) => Number(n || 0).toLocaleString("tr-TR", { maximumFractionDigits: 0 });
export const fmtPct = (n) => (Number(n || 0)).toFixed(2);

// Sum of (qty × denom) from a denomination map
export const sumDenoms = (map, denoms) =>
  denoms.reduce((s, d) => s + (Number(map?.[d] || 0) * d), 0);

// Compute Total Fill (sum of positive amounts) and Total Credit (sum of |negative amounts|) from slips
export function slipsTotals(slips) {
  let fill = 0, credit = 0;
  (slips || []).forEach((s) => {
    const a = Number(s?.amount || 0);
    if (a > 0) fill += a;
    else if (a < 0) credit += -a;
  });
  return { fill, credit };
}

// Tables Close formula (Excel parity with practical UX guard):
//   Only count denoms where user EXPLICITLY entered a close value (key present in t.close).
//   Skipping unentered denoms prevents phantom "all chips lost" outflows when user fills
//   only one row of a multi-denom float (common UX pattern).
//   For each entered denom: delta = Close[d] - FloatQty[d]
//     delta < 0 (chips decreased) → |delta| × d added to FILL
//     delta > 0 (chips increased) →  delta  × d added to CREDIT
//   Difference = Σ delta × d (signed)  → equals Credit − Fill
export function closeDeltaCalc(t, denoms) {
  const closeMap = t.close || {};
  let fill = 0, credit = 0, difference = 0, closeTotal = 0, floatTotal = 0;
  let hasClose = false;
  (denoms || []).forEach((d) => {
    const qty = Number(t.float_qty?.[d] || 0);
    floatTotal += qty * d;
    const closeKey = String(d);
    // Skip denoms not explicitly entered by user
    if (!(closeKey in closeMap)) return;
    const close = Number(closeMap[closeKey]);
    if (Number.isNaN(close)) return;
    hasClose = true;
    closeTotal += close * d;
    const delta = close - qty;
    difference += delta * d;
    if (delta < 0) fill += -delta * d;
    else if (delta > 0) credit += delta * d;
  });
  // All entered close values are 0 → table not closed (same as empty columns)
  if (!hasClose || closeTotal === 0) return { fill: 0, credit: 0, difference: 0, floatTotal, closeTotal: 0, hasClose: false };
  return { fill, credit, difference, floatTotal, closeTotal, hasClose: true };
}

// Half-up rounding (≥ 0.50 → up, ≤ 0.49 → down) — matches Excel ROUND() behavior.
// We KEEP raw qty inputs intact (user-entered values are unchanged) and store the
// non-rounded conversion result alongside (eurUsdRaw etc.) in case future logic needs it.
const roundHalfUp = (n) => {
  const v = Number(n) || 0;
  return Math.sign(v) * Math.floor(Math.abs(v) + 0.5);
};

// Per-table aggregates
export function tableCalc(t, denomsLookup, rates) {
  const {
    plaque_denoms = [], cash_usd_denoms = [], cash_eur_denoms = [],
    cash_try_denoms = [], cash_gbp_denoms = [], float_denoms = [],
  } = denomsLookup || {};
  const plaque = sumDenoms(t.plaque, plaque_denoms);
  // Per-denom sums (auditable breakdown)
  const usdFromDenom = sumDenoms(t.cash_usd, cash_usd_denoms);
  const eurFromDenom = sumDenoms(t.cash_eur, cash_eur_denoms);
  const tryFromDenom = sumDenoms(t.cash_try, cash_try_denoms);
  const gbpFromDenom = sumDenoms(t.cash_gbp, cash_gbp_denoms);
  // Machine totals (operator enters direct cash counted by the counting machine).
  // When >0, OVERRIDE the per-denom sum for that currency. Per-denom inputs stay
  // for audit but the total drives Drop calculation.
  const usd = Number(t.cash_usd_total || 0) > 0 ? Number(t.cash_usd_total) : usdFromDenom;
  const eurRaw = Number(t.cash_eur_total || 0) > 0 ? Number(t.cash_eur_total) : eurFromDenom;
  const tryRaw = Number(t.cash_try_total || 0) > 0 ? Number(t.cash_try_total) : tryFromDenom;
  const gbpRaw = Number(t.cash_gbp_total || 0) > 0 ? Number(t.cash_gbp_total) : gbpFromDenom;
  // Excel ROUND() applied per-currency BEFORE summing into Drop (matches AR!G21/I21/K21)
  // Raw float kept too (eurUsdRaw, tryUsdRaw, gbpUsdRaw) — user-entered qty is never modified
  const eurUsdRaw = eurRaw * Number(rates?.eur || 0);
  const tryUsdRaw = Number(rates?.try || 0) ? tryRaw / Number(rates.try) : 0;
  const gbpUsdRaw = gbpRaw * Number(rates?.gbp || 0);
  const eurUsd = roundHalfUp(eurUsdRaw);
  const tryUsd = roundHalfUp(tryUsdRaw);
  const gbpUsd = roundHalfUp(gbpUsdRaw);
  const cashUsdTotal = usd + eurUsd + tryUsd + gbpUsd;

  // Tables Close → chip delta-based Fill/Credit (Excel C132/C133)
  const closeCalc = closeDeltaCalc(t, float_denoms.length ? float_denoms : plaque_denoms);
  // Fill & Credit slips → slipFill (positive amounts) and slipCredit (negative amounts)
  // Excel: C8 (per-table Fill) = (Diff<0 ? Diff : 0) + (-slipFill)
  //        E8 (per-table Credit) = (Diff>0 ? Diff : 0) + slipCredit
  // → fill_raw and credit_raw are ALWAYS ADDITIVE of close-delta AND slip contributions
  const slipTotals = slipsTotals(t.slips || []);
  // Net the close-delta into per-direction positive amounts
  const closeNet = closeCalc.credit - closeCalc.fill; // signed; positive = chip increase
  const closeFillContribution = closeNet < 0 ? -closeNet : 0;   // chip net outflow
  const closeCreditContribution = closeNet > 0 ? closeNet : 0;  // chip net inflow
  // Total raw fill = close-delta outflow + slips marked as Fill
  const fillRaw = closeFillContribution + (slipTotals.fill || 0);
  const creditRaw = closeCreditContribution + (slipTotals.credit || 0);
  // Legacy fallback fields kept for backward compat when nothing else exists
  const finalFillRaw = (fillRaw === 0 && creditRaw === 0 && !closeCalc.hasClose && (t.slips || []).length === 0) ? Number(t.fill || 0) : fillRaw;
  const finalCreditRaw = (fillRaw === 0 && creditRaw === 0 && !closeCalc.hasClose && (t.slips || []).length === 0) ? Number(t.credit || 0) : creditRaw;
  const net = finalCreditRaw - finalFillRaw;

  // Per-table DISPLAY values (Excel AR/BJ/etc. sheet convention)
  //   Excel C8 (Fill) = IF(Diff<0, Diff, 0) + (-slipFill)
  //   Excel E8 (Credit) = IF(Diff>0, Diff, 0) + slipCredit
  //   ⇒ Fill and Credit are NEVER netted — shown SEPARATELY in their own cells
  // Fill cell = -fillRaw (signed negative when chips lost / slipFill present)
  // Credit cell = +creditRaw (signed positive when chips gained / slipCredit present)
  const fill = finalFillRaw > 0 ? -finalFillRaw : 0;     // ≤ 0
  const credit = finalCreditRaw > 0 ? finalCreditRaw : 0;  // ≥ 0

  // Drop = Plaque_$ + USD_$ + EUR_$ + TRY_$ + GBP_$ (Excel AR!I8 = SUM(C21:L21))
  // C21 is the Plaque chip total in $ (sum qty × denom); E21..K21 are cash currencies in $
  const drop = plaque + cashUsdTotal;
  // Difference = Close_total − Float_total + slip net (= NET when close has entries, else slip net)
  const difference = (closeCalc.hasClose ? closeCalc.difference : 0) + (slipTotals.credit || 0) - (slipTotals.fill || 0);
  // Excel formula: Result = Difference + Drop  (signed)
  const result = difference + drop;
  const hold = drop ? (result / drop) * 100 : 0;
  return {
    plaque, usd, eurRaw, tryRaw, gbpRaw, eurUsd, tryUsd, gbpUsd,
    eurUsdRaw, tryUsdRaw, gbpUsdRaw,  // unrounded conversion results (küsürat preserved for audit)
    cashUsdTotal,
    fillRaw: finalFillRaw, creditRaw: finalCreditRaw,  // raw per-table totals (includes slips)
    // Excel Tables Close grid values (NO slips — pure chip qty delta)
    tablesCloseFill: closeCalc.fill,            // Excel C132 = Σ chip decreases × denom
    tablesCloseCredit: closeCalc.credit,        // Excel C133 = Σ chip increases × denom
    tablesCloseDifference: closeCalc.difference, // Excel C134 = Σ per-denom delta (entered only)
    slipFill: slipTotals.fill || 0,
    slipCredit: slipTotals.credit || 0,
    closeFill: closeFillContribution,
    closeCredit: closeCreditContribution,
    fill, credit,              // signed net (for per-table Cash Count Sheet view)
    net,                       // raw net = credit_raw − fill_raw
    drop, result, hold, difference,
    floatTotal: closeCalc.floatTotal, closeTotal: closeCalc.closeTotal,
    hasClose: closeCalc.hasClose,
  };
}
