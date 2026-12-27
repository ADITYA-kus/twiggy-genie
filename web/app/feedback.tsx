const stages = [
  "PLACED",
  "ACCEPTED",
  "PREPARING",
  "OUT_FOR_DELIVERY",
  "DELIVERED",
];

export function DeliverySteps({ status }: { status: string }) {
  const index = stages.indexOf(status);
  if (index < 0) return null;
  return (
    <div
      className="delivery-steps"
      role="progressbar"
      aria-label="Delivery progress"
      aria-valuemin={1}
      aria-valuemax={stages.length}
      aria-valuenow={index + 1}
      aria-valuetext={status.toLowerCase().replaceAll("_", " ")}
    >
      {stages.map((stage, i) => (
        <span key={stage} className={i <= index ? "reached" : undefined} />
      ))}
    </div>
  );
}

export function Loading({
  label,
  count = 1,
}: {
  label: string;
  count?: number;
}) {
  return (
    <div role="status" className="loading-block">
      {label}
      <div aria-hidden="true">
        {Array.from({ length: count }, (_, i) => (
          <div className="placeholder-card" key={i}>
            <span />
            <span />
            <span />
          </div>
        ))}
      </div>
    </div>
  );
}
