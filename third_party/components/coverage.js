(() => {
  // packages/ui/src/lib/coverage-color.ts
  function coverageMark(fraction, stops) {
    const clamp = (value) => Math.min(1, Math.max(0, Number.isFinite(value) ? value : 0));
    const pct = (value) => `${(clamp(value) * 100).toFixed(2)}%`;
    const toMet = clamp((fraction - stops.low) / Math.max(stops.high - stops.low, 0.001));
    const beyond = clamp((fraction - stops.high) / Math.max(1 - stops.high, 0.001));
    const below = fraction < stops.low;
    return {
      "--eld-coverage": fraction.toFixed(4),
      "--eld-coverage-from": below ? "var(--coverage-low)" : "var(--coverage-partial)",
      "--eld-coverage-to": below ? "var(--coverage-partial)" : "var(--coverage-met)",
      "--eld-coverage-mix": pct(below ? fraction / Math.max(stops.low, 0.001) : fraction < stops.high ? toMet * 0.65 : 0.65 + 0.35 * beyond),
      "--eld-coverage-settled": pct(toMet)
    };
  }

  // rex-entry.ts
  globalThis.coverageMark = coverageMark;
})();
