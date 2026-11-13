import { Moon, Sun } from "lucide-react";
import { toast } from "sonner";
import { useAuth } from "@/contexts/AuthContext";
import { DEFAULT_THEME, NIGHT_THEME, THEMES } from "@/theme/themes";

// Day / night switch of the signed-in user, saved on the account (like the earlier "Gece Modu" button)
export default function ThemePicker() {
  const { user, setTheme } = useAuth();
  const current = THEMES.some((t) => t.id === user?.theme) ? user.theme : DEFAULT_THEME;
  const night = current === NIGHT_THEME;
  const next = night ? DEFAULT_THEME : NIGHT_THEME;
  const change = async () => {
    const ok = await setTheme(next);
    const name = THEMES.find((t) => t.id === next)?.name;
    if (ok) toast.success(`Görünüm: ${name}`, { description: "Hesabınıza kaydedildi; her bilgisayarda aynı görünür." });
    else toast.error("Görünüm bu bilgisayarda uygulandı ama hesaba kaydedilemedi");
  };
  const Icon = night ? Sun : Moon;
  return (
    <button
      type="button"
      onClick={change}
      data-testid="theme-picker"
      aria-pressed={night}
      className="w-full h-9 inline-flex items-center justify-center gap-2 rounded-lg border border-white/10 bg-white/5 text-slate-200 text-xs font-medium hover:bg-white/10 transition-colors"
    >
      <Icon className="w-4 h-4" />
      {night ? "Gündüz Modu" : "Gece Modu"}
    </button>
  );
}
