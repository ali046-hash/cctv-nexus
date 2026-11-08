import { useEffect, useRef, useState } from "react";
import { ArrowUp } from "lucide-react";

/**
 * Floating "scroll to top" button.
 * Auto-detects the scroll container (<main> or window).
 */
export default function ScrollToTopButton() {
  const [visible, setVisible] = useState(false);
  const targetRef = useRef(null);
  const rafRef = useRef(0);

  useEffect(() => {
    const main = document.querySelector("main");
    const useWindow = !main || getComputedStyle(main).overflowY === "visible";
    const target = useWindow ? window : main;
    targetRef.current = target;

    const getScrollTop = () =>
      target === window ? (window.scrollY || document.documentElement.scrollTop) : target.scrollTop;

    const onScroll = () => {
      if (rafRef.current) return;
      rafRef.current = requestAnimationFrame(() => {
        setVisible(getScrollTop() > 300);
        rafRef.current = 0;
      });
    };

    target.addEventListener("scroll", onScroll, { passive: true });
    onScroll();
    return () => {
      target.removeEventListener("scroll", onScroll);
      if (rafRef.current) cancelAnimationFrame(rafRef.current);
    };
  }, []);

  const goTop = () => {
    const t = targetRef.current;
    if (!t) return;
    if (t === window) window.scrollTo({ top: 0, behavior: "smooth" });
    else t.scrollTo({ top: 0, behavior: "smooth" });
  };

  return (
    <button
      type="button"
      onClick={goTop}
      aria-label="En üste çık"
      title="En üste çık"
      data-testid="scroll-to-top-btn"
      className={`fixed bottom-6 right-6 z-40 w-11 h-11 rounded-full bg-amber-400 text-slate-900 shadow-lg shadow-amber-500/30 flex items-center justify-center hover:bg-amber-300 hover:scale-105 active:scale-95 transition-all duration-200 ${
        visible ? "opacity-100 translate-y-0 pointer-events-auto" : "opacity-0 translate-y-4 pointer-events-none"
      }`}
    >
      <ArrowUp className="w-5 h-5" strokeWidth={2.5} />
    </button>
  );
}
