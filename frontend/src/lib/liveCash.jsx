import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { wsUrl } from "@/lib/api";

const ROOT = ["date", "rates", "slot_drop", "slot_result", "cash_game_result", "notes"];
const FIELDS = [
  "float_qty", "plaque", "close", "close_time", "cash_usd", "cash_eur", "cash_try", "cash_gbp",
  "cash_usd_total", "cash_eur_total", "cash_try_total", "cash_gbp_total", "slips", "fill", "credit",
];
const tkey = (t) => `${t.game_code}-${t.table_no}`;
const isObj = (v) => v && typeof v === "object" && !Array.isArray(v);
const same = (a, b) => a === b || JSON.stringify(a) === JSON.stringify(b);

export function diffForms(prev, cur) {
  const ops = [];
  ROOT.forEach((k) => { if (!same(prev[k], cur[k])) ops.push({ key: null, field: k, value: cur[k] ?? null }); });
  if (prev.tables === cur.tables) return ops;
  const pm = {};
  (prev.tables || []).forEach((t) => { pm[tkey(t)] = t; });
  (cur.tables || []).forEach((t) => {
    const p = pm[tkey(t)];
    if (!p || p === t) return;
    FIELDS.forEach((f) => {
      const a = p[f], b = t[f];
      if (a === b) return;
      if (isObj(a) || isObj(b)) {
        const A = a || {}, B = b || {};
        new Set([...Object.keys(A), ...Object.keys(B)]).forEach((s) => {
          if (A[s] !== B[s]) ops.push({ key: tkey(t), field: f, sub: s, value: B[s] ?? null });
        });
      } else if (!same(a, b)) {
        ops.push({ key: tkey(t), field: f, value: b ?? null });
      }
    });
  });
  return ops;
}

export function applyOps(form, ops) {
  let next = { ...form };
  const byKey = {};
  ops.forEach((op) => {
    if (!op.key) { if (ROOT.includes(op.field)) next[op.field] = op.value; return; }
    (byKey[op.key] = byKey[op.key] || []).push(op);
  });
  if (Object.keys(byKey).length) {
    next.tables = (next.tables || []).map((t) => {
      const list = byKey[tkey(t)];
      if (!list) return t;
      const n = { ...t };
      list.forEach((op) => {
        if (op.sub != null) {
          const m = { ...(n[op.field] || {}) };
          if (op.value == null) delete m[op.sub]; else m[op.sub] = op.value;
          n[op.field] = m;
        } else {
          n[op.field] = op.value;
        }
      });
      return n;
    });
  }
  return next;
}

export const EditorsContext = createContext({});

// Names of other PCs currently typing in a table
export function EditingBadge({ tkey }) {
  const editors = useContext(EditorsContext);
  const names = [...new Set(Object.values(editors).filter((e) => e.key === tkey).map((e) => e.by))];
  if (!names.length) return null;
  return (
    <span data-testid={`editing-${tkey}`} className="ml-2 inline-flex items-center gap-1 text-[10px] font-bold uppercase bg-red-600 text-white px-1.5 py-0.5 rounded animate-pulse align-middle">
      ✎ {names.join(", ")}
    </span>
  );
}

const keyFromEl = (el) => {
  if (!el || !el.closest) return null;
  const sheet = el.closest("[data-cash-sheet]");
  if (sheet) return sheet.dataset.cashSheet;
  if (el.dataset && el.dataset.navGame && el.dataset.navTable) return `${el.dataset.navGame}-${el.dataset.navTable}`;
  return null;
};

// Live multi-PC sync for an existing cash count. Returns { connected, peers }.
export function useLiveCash({ id, enabled, form, setForm, docToForm, gamesRef }) {
  const [connected, setConnected] = useState(false);
  const [peers, setPeers] = useState(0);
  const [editors, setEditors] = useState({});
  const focusKeyRef = useRef(null);
  const wsRef = useRef(null);
  const prevRef = useRef(null);
  const readyRef = useRef(false);
  const queueRef = useRef([]);
  const timerRef = useRef(null);
  const docToFormRef = useRef(docToForm);
  docToFormRef.current = docToForm;

  const flush = useCallback(() => {
    timerRef.current = null;
    const ws = wsRef.current;
    if (!ws || ws.readyState !== 1 || !queueRef.current.length) return;
    const ops = queueRef.current;
    queueRef.current = [];
    if (gamesRef?.current) ops.push({ key: null, field: "games", value: gamesRef.current });
    ws.send(JSON.stringify({ type: "ops", ops }));
  }, [gamesRef]);

  useEffect(() => {
    if (!enabled || !id) return undefined;
    let closed = false;
    let retry = null;
    const connect = () => {
      // The token is sent as the first message, never in the address
      const url = wsUrl(`/ws/cashcount/${id}`);
      const ws = new WebSocket(url);
      wsRef.current = ws;
      ws.onopen = () => {
        ws.send(JSON.stringify({ type: "auth", token: localStorage.getItem("auth_token") || "" }));
        setConnected(true);
      };
      ws.onmessage = (ev) => {
        const msg = JSON.parse(ev.data);
        if (msg.type === "snapshot") {
          let base = docToFormRef.current(msg.doc);
          if (queueRef.current.length) base = applyOps(base, queueRef.current);
          prevRef.current = base;
          readyRef.current = true;
          setEditors(msg.focus || {});
          if (focusKeyRef.current) ws.send(JSON.stringify({ type: "focus", key: focusKeyRef.current }));
          setForm(base);
          flush();
        } else if (msg.type === "ops") {
          if (prevRef.current) prevRef.current = applyOps(prevRef.current, msg.ops);
          setForm((f) => applyOps(f, msg.ops));
        } else if (msg.type === "focus") {
          setEditors((m) => {
            const n = { ...m };
            if (msg.key) n[msg.cid] = { by: msg.by, key: msg.key }; else delete n[msg.cid];
            return n;
          });
        } else if (msg.type === "presence") {
          setPeers(msg.count);
        }
      };
      ws.onclose = () => {
        setConnected(false);
        readyRef.current = false;
        if (!closed) retry = setTimeout(connect, 1000);
      };
    };
    connect();
    return () => {
      closed = true;
      clearTimeout(retry);
      if (wsRef.current) wsRef.current.close();
      readyRef.current = false;
    };
  }, [id, enabled, setForm, flush]);

  useEffect(() => {
    if (!enabled) return undefined;
    const send = (key) => {
      if (key === focusKeyRef.current) return;
      focusKeyRef.current = key;
      const ws = wsRef.current;
      if (ws && ws.readyState === 1) ws.send(JSON.stringify({ type: "focus", key }));
    };
    const onIn = (e) => send(keyFromEl(e.target));
    const onOut = (e) => { if (!keyFromEl(e.relatedTarget)) send(null); };
    document.addEventListener("focusin", onIn);
    document.addEventListener("focusout", onOut);
    return () => {
      document.removeEventListener("focusin", onIn);
      document.removeEventListener("focusout", onOut);
    };
  }, [enabled]);

  useEffect(() => {
    if (!readyRef.current || !prevRef.current) { prevRef.current = form; return; }
    const ops = diffForms(prevRef.current, form);
    prevRef.current = form;
    if (!ops.length) return;
    queueRef.current.push(...ops);
    if (!timerRef.current) timerRef.current = setTimeout(flush, 60);
  }, [form]); // eslint-disable-line react-hooks/exhaustive-deps

  return { connected, peers, editors };
}
