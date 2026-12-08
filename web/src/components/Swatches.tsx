import { CountUp } from "./Motion";

export interface Swatch {
  code: string;
  name: string;
  value: string;
  lines: [string, string][];
  tone: "navy" | "ice" | "blue" | "glow";
}

// The swatch card from the nature palette posters: solid blocks with small spec text,
// and a white caption strip underneath.
export function Swatches({ swatches, caption, className = "" }: { swatches: Swatch[]; caption: string; className?: string }) {
  return (
    <figure className={`swatches ${className}`}>
      <div className="swatch-row">
        {swatches.map((swatch) => (
          <div key={swatch.code} className={`swatch swatch-${swatch.tone}`}>
            <strong>{swatch.code}</strong>
            <span className="swatch-name">{swatch.name}</span>
            <span className="swatch-value"><CountUp value={swatch.value} /></span>
            <dl>
              {swatch.lines.map(([label, text]) => (
                <div key={label}><dt>{label}</dt><dd>{text}</dd></div>
              ))}
            </dl>
          </div>
        ))}
      </div>
      <figcaption>{caption}</figcaption>
    </figure>
  );
}
