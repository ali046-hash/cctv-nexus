// Banner photos are shipped with the app (public/banners) so pages render fully offline.
const IMG = (name) => `/banners/${name}.jpg`;

const BANNERS = [
  ["/incidents", IMG("incidents")],
  ["/cash-count", IMG("cash-count")],
  ["/tip-count", IMG("tip-count")],
  ["/cctv-log", IMG("cctv")],
  ["/blacklist", IMG("blacklist")],
  ["/stats", IMG("stats")],
  ["/users", IMG("users")],
  ["/audit", IMG("audit")],
  ["/system", IMG("users")],
];

export const SIDEBAR_IMG = IMG("cctv");

// A quiet topic photo behind the top-right of the page header, fading into the theme background
export default function PageBanner({ pathname }) {
  const hit = BANNERS.find(([p]) => pathname.startsWith(p));
  if (!hit) return null;
  return (
    <div className="page-banner pointer-events-none absolute top-0 right-0 h-[15rem] w-[46%] overflow-hidden" aria-hidden data-testid="page-banner">
      <img src={hit[1]} alt="" className="w-full h-full object-cover" />
      <div className="absolute inset-0" style={{ background: "linear-gradient(90deg, rgb(var(--nx-bg)) 0%, rgb(var(--nx-bg) / 0.55) 45%, transparent 100%)" }} />
      <div className="absolute inset-0" style={{ background: "linear-gradient(0deg, rgb(var(--nx-bg)) 0%, transparent 70%)" }} />
    </div>
  );
}
