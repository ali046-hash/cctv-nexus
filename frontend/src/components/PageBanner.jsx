const IMG = (id) => `https://images.unsplash.com/${id}?auto=format&fit=crop&w=1200&q=70`;

const BANNERS = [
  ["/incidents", IMG("photo-1554936970-e49a373f6967")],
  ["/cash-count", IMG("photo-1626775238053-4315516eedc9")],
  ["/tip-count", IMG("photo-1534951009808-766178b47a4f")],
  ["/cctv-log", IMG("photo-1708807472445-d33589e6b090")],
  ["/blacklist", IMG("photo-1639503547276-90230c4a4198")],
  ["/stats", IMG("photo-1551288049-bebda4e38f71")],
  ["/users", IMG("photo-1566245024852-04fbf7842ce9")],
  ["/audit", IMG("photo-1526628953301-3e589a6a8b74")],
];

export const SIDEBAR_IMG = IMG("photo-1708807472445-d33589e6b090");

// Faded topic image behind the top-right of every page
export default function PageBanner({ pathname }) {
  const hit = BANNERS.find(([p]) => pathname.startsWith(p));
  if (!hit) return null;
  return (
    <div className="page-banner pointer-events-none absolute top-0 right-0 h-64 w-[48%] overflow-hidden" aria-hidden data-testid="page-banner">
      <img src={hit[1]} alt="" className={`w-full h-full object-cover saturate-50 ${hit[0] === "/blacklist" ? "opacity-20" : "opacity-40"}`} />
      <div className="absolute inset-0 bg-gradient-to-r from-[#f3f7fc] via-[#f3f7fc]/40 to-transparent" />
      <div className="absolute inset-0 bg-gradient-to-t from-[#f3f7fc] via-transparent to-transparent" />
      <div className="absolute right-10 top-[92px] text-5xl font-black tracking-tight text-slate-400/25 select-none">CCTV NEXUS</div>
    </div>
  );
}
