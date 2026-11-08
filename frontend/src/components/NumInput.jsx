import { forwardRef, useMemo } from "react";

const INT_FMT = new Intl.NumberFormat("tr-TR", { maximumFractionDigits: 0 });

const parseNum = (raw) => {
  if (raw === "" || raw == null) return null;
  const s = String(raw).replace(/[^\d-]/g, "");
  if (s === "" || s === "-") return s === "-" ? "-" : null;
  const n = Number(s);
  return Number.isFinite(n) ? n : null;
};

const formatNum = (n) => (n == null || n === "" ? "" : n === "-" ? "-" : INT_FMT.format(n));

// NumInput — thousand-separated integer input.
// onChange(null) when cleared (so parents can delete the map key / treat as "no entry").
// Parents that want a numeric default should coerce null → 0 at save time.
const NumInput = forwardRef(function NumInput(
  { value, onChange, allowNegative = true, placeholder, className = "", onKeyDown, ...rest },
  ref,
) {
  const display = useMemo(() => {
    if (value === "" || value == null) return "";
    const n = typeof value === "number" ? value : parseNum(value);
    return formatNum(n);
  }, [value]);

  const handleChange = (e) => {
    const raw = e.target.value;
    if (raw === "") return onChange(null);
    const neg = allowNegative && raw.trim().startsWith("-");
    const digits = raw.replace(/[^\d]/g, "");
    if (digits === "") return onChange(neg ? "-" : null);
    const n = Number(digits) * (neg ? -1 : 1);
    onChange(n);
  };

  return (
    <input
      ref={ref}
      type="text"
      inputMode="numeric"
      autoComplete="off"
      value={display}
      onChange={handleChange}
      onKeyDown={onKeyDown}
      placeholder={placeholder}
      className={className}
      {...rest}
    />
  );
});

export default NumInput;
export { formatNum };
