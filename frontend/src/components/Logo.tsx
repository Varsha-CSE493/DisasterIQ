/** DisasterIQ mark: an orbital "sensing" arc around a shelter-cum-signal glyph. */
export function Logo({ size = 34, withWordmark = false }: { size?: number; withWordmark?: boolean }) {
  return (
    <span className="inline-flex items-center gap-2.5">
      <svg width={size} height={size} viewBox="0 0 40 40" role="img" aria-label="DisasterIQ logo" className="shrink-0">
        <defs>
          <linearGradient id="diqTile" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor="#12948A" />
            <stop offset="100%" stopColor="#0E6E69" />
          </linearGradient>
        </defs>
        <rect x="1" y="1" width="38" height="38" rx="11" fill="url(#diqTile)" />
        <path
          d="M20 29.5c-3.5-3.1-6.4-6.2-6.4-9.9a6.4 6.4 0 1 1 12.8 0c0 3.7-2.9 6.8-6.4 9.9Z"
          fill="none"
          stroke="#F7F5F0"
          strokeWidth="1.9"
          strokeLinejoin="round"
        />
        <circle cx="20" cy="19.6" r="2.15" fill="#F7F5F0" />
        <path d="M9.5 12.5A13 13 0 0 1 20 5.2" stroke="#F7F5F0" strokeOpacity="0.55" strokeWidth="1.6" strokeLinecap="round" />
        <path d="M30.5 12.5A13 13 0 0 0 20 5.2" stroke="#E8C88B" strokeOpacity="0.85" strokeWidth="1.6" strokeLinecap="round" />
      </svg>
      {withWordmark && (
        <span className="font-display text-[17px] font-semibold tracking-[-0.02em] text-ink-900">
          Disaster<span className="text-teal-600">IQ</span>
        </span>
      )}
    </span>
  )
}
