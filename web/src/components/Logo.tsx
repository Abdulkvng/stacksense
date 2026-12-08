// Two stacked swatches from the brand palette; where they overlap is the part StackSense shows you.
export function LogoMark({ size = 22 }: { size?: number }) {
  return (
    <svg viewBox="0 0 24 24" width={size} height={size} aria-hidden="true">
      <rect x="2" y="2" width="13" height="13" fill="var(--ice)" />
      <rect x="9" y="9" width="13" height="13" fill="var(--pen)" />
      <rect x="9" y="9" width="6" height="6" fill="var(--fg)" />
    </svg>
  );
}

export function Logo() {
  return (
    <span className="logo">
      <LogoMark />
      stacksense
    </span>
  );
}
