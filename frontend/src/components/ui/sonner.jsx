import { useEffect, useState } from "react"
import { Toaster as Sonner, toast } from "sonner"

// Notifications follow the interface theme (dark only in Gece Modu)
const themeMode = () => (document.documentElement.dataset.theme === "night" ? "dark" : "light")

const Toaster = ({ ...props }) => {
  const [mode, setMode] = useState(themeMode)
  useEffect(() => {
    const obs = new MutationObserver(() => setMode(themeMode()))
    obs.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] })
    return () => obs.disconnect()
  }, [])

  return (
    <Sonner
      theme={mode}
      className="toaster group"
      toastOptions={{
        classNames: {
          toast:
            "group toast group-[.toaster]:bg-card group-[.toaster]:text-foreground group-[.toaster]:border-border group-[.toaster]:shadow-lg",
          description: "group-[.toast]:text-muted-foreground",
          actionButton:
            "group-[.toast]:bg-primary group-[.toast]:text-primary-foreground",
          cancelButton:
            "group-[.toast]:bg-muted group-[.toast]:text-muted-foreground",
        },
      }}
      {...props} />
  );
}

export { Toaster, toast }
