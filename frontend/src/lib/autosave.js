import { useEffect, useRef } from "react";

const INTERVAL_MS = 3 * 60 * 1000;

// Saves every 3 minutes if the user touched the form since the last save.
export function useAutosave(save, enabled = true) {
  const containerRef = useRef(null);
  const dirtyRef = useRef(false);
  const saveRef = useRef(save);
  saveRef.current = save;

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return undefined;
    const mark = () => { dirtyRef.current = true; };
    ["input", "change", "keydown", "pointerup"].forEach((e) => el.addEventListener(e, mark, true));
    return () => ["input", "change", "keydown", "pointerup"].forEach((e) => el.removeEventListener(e, mark, true));
  });

  useEffect(() => {
    if (!enabled) return undefined;
    const t = setInterval(() => {
      if (!dirtyRef.current) return;
      dirtyRef.current = false;
      saveRef.current({ auto: true });
    }, INTERVAL_MS);
    return () => clearInterval(t);
  }, [enabled]);

  return containerRef;
}
