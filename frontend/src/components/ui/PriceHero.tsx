interface Props {
  current: number;
  proposed: number;
}

// Spec section 2: the current -> proposed price comparison shown at the
// top of every Recommendation Detail page.
export function PriceHero({ current, proposed }: Props) {
  const pct = current ? ((proposed - current) / current) * 100 : 0;
  const up = pct > 0;
  return (
    <div className="price-hero">
      <div className="price-block">
        <span className="amount">₹{current.toFixed(2)}</span>
        <span className="caption">Current</span>
      </div>
      <span className="arrow">→</span>
      <div className="price-block proposed">
        <span className="amount">₹{proposed.toFixed(2)}</span>
        <span className="caption">Proposed</span>
      </div>
      <div className="delta">
        <div className={`pct ${up ? "up" : pct < 0 ? "down" : ""}`}>
          {pct >= 0 ? "+" : ""}
          {pct.toFixed(1)}%
        </div>
      </div>
    </div>
  );
}
