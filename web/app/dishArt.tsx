import { memo } from "react";

// The catalogue has no photos. Draw each illustration once and reference it
// from every size or restaurant variant of the dish.
const artwork: [RegExp, string, string][] = [
  [/dosa/i, "dosa", "#f6e7c5"],
  [/idli/i, "idli", "#dae9db"],
  [/medu vada/i, "vada", "#f6e5cb"],
  [/vada pav|dabeli|pav bhaji/i, "pav", "#f7ddcb"],
  [/brownie|chikki/i, "brownie", "#ebded5"],
  [/gulab/i, "gulab", "#f6e2cd"],
  [/custard|rasmalai/i, "sweet", "#f6e6cc"],
  [/noodle/i, "noodles", "#f8dece"],
  [/biryani|fried rice/i, "biryani", "#f7e4c7"],
  [/upma/i, "upma", "#f2e8c8"],
  [/rice|khichdi/i, "rice", "#e6ebce"],
  [/thali|chole/i, "thali", "#efe6d6"],
  [/paratha/i, "bread", "#f5dfc8"],
  [/pani puri/i, "puri", "#e3ebd6"],
  [/salad|bowl|chaat|bhel/i, "salad", "#dcebdc"],
  [/roll/i, "wrap", "#e6ebce"],
  [/paneer/i, "paneer", "#fae2cf"],
  [/dal|rogan|manchurian/i, "stew", "#efe3cf"],
];

export function DishArt({ name }: { name: string }) {
  const [, id, tint] = artwork.find(([match]) => match.test(name)) ?? [
    null,
    "curry",
    "#f4dfce",
  ];
  return (
    <svg
      className="dish-art"
      viewBox="-100 -78 200 156"
      aria-hidden="true"
      style={{ backgroundColor: tint }}
    >
      <g filter="url(#plate-shadow)">
        <circle r="68" fill="#fffdf6" />
        <circle r="62" fill="url(#glaze)" stroke="#ede7d9" />
        <use href={"#food-" + id} />
      </g>
    </svg>
  );
}

const angles = Array.from({ length: 8 }, (_, i) => 45 * i);
function Scatter({
  kind,
  count,
  radius = 48,
}: {
  kind: string;
  count: number;
  radius?: number;
}) {
  return Array.from({ length: count }, (_, i) => {
    const distance = radius * Math.sqrt((i + 0.5) / count);
    return (
      <use
        key={i}
        href={"#" + kind}
        transform={`rotate(${i * 137.508}) translate(${distance} 0) rotate(${i * 41})`}
      />
    );
  });
}

export const DishSymbols = memo(function DishSymbols() {
  return (
    <svg
      aria-hidden="true"
      width="0"
      height="0"
      style={{ position: "absolute" }}
    >
      <defs>
        <filter id="plate-shadow" x="-25%" y="-25%" width="150%" height="160%">
          <feDropShadow
            dx="1"
            dy="4"
            stdDeviation="4"
            floodColor="#52331d"
            floodOpacity=".24"
          />
        </filter>
        {[
          ["glaze", "#fffef7", "#f6f3e7", "#ded9c9"],
          ["saffron", "#ffe884", "#eb962d", "#ae5017"],
          ["toast", "#ffdb8c", "#d67a2c", "#86370e"],
          ["sauce", "#ffab42", "#e6651c", "#9b3113"],
          ["syrup", "#d57635", "#903615", "#531e12"],
          ["cream", "#fffefa", "#fff9df", "#ddd2a8"],
        ].map(([id, a, b, c]) => (
          <radialGradient id={id} key={id} cx=".4" cy=".36" r=".68">
            <stop stopColor={a} />
            <stop offset=".74" stopColor={b} />
            <stop offset="1" stopColor={c} />
          </radialGradient>
        ))}
        <linearGradient id="crisp" x1="0" x2="0" y1="0" y2="1">
          <stop stopColor="#b85a13" />
          <stop offset=".26" stopColor="#ffda78" />
          <stop offset=".68" stopColor="#e69b32" />
          <stop offset="1" stopColor="#98400e" />
        </linearGradient>
        <g id="leaf">
          <path d="M-9 1Q-3-10 9-2Q5 7-9 1" fill="#36813c" />
          <path d="M-8 1L7-2" stroke="#91bd55" />
        </g>
        <g id="grain">
          <ellipse rx="4.5" ry="1.5" fill="#fff8d8" />
          <ellipse cy="3" rx="3" ry="1" fill="#b57525" opacity=".55" />
        </g>
        <g id="garnish">
          <Scatter count={9} kind="leaf" radius={35} />
          <path
            d="M-27-27l5 4m4 44l-4 4m49-19l6 2M8-8l5 3M0 39l-6-2"
            stroke="#b63717"
            strokeWidth="4"
            strokeLinecap="round"
          />
        </g>
        <g id="chutney">
          <circle r="16" fill="#fffdf2" stroke="#c3b9a2" />
          <circle r="13" fill="currentColor" />
          <use href="#leaf" transform="rotate(-45) scale(.7)" />
        </g>
        <g id="sides">
          <use href="#chutney" x="-33" y="-29" color="#e97d23" />
          <use href="#chutney" y="-43" color="#fff3cd" />
          <use href="#chutney" x="34" y="-28" color="#a3bf54" />
        </g>
        <g id="food-dosa" transform="rotate(-25)">
          <use href="#sides" />
          <rect
            x="-64"
            y="-5"
            width="128"
            height="33"
            rx="7"
            fill="url(#crisp)"
          />
          <ellipse
            cx="59"
            cy="12"
            rx="6"
            ry="15"
            fill="#88400e"
            stroke="#f7ba53"
            strokeWidth="3"
          />
          <path
            d="M-57 18H47M-59 7H49"
            stroke="#ad5314"
            strokeDasharray="3 4 1 8"
            opacity=".6"
          />
          <use href="#leaf" x="-4" y="42" />
        </g>
        <g id="food-wrap" transform="rotate(50)">
          <use href="#sides" />
          {[-8, 22].map((y) => (
            <g key={y} transform={`translate(0 ${y})`}>
              <rect
                x="-48"
                y="-14"
                width="96"
                height="28"
                rx="8"
                fill="url(#crisp)"
              />
              <path
                d="M-42-12l8 24m8-24l8 24m8-24l8 24"
                stroke="#99431b"
                strokeWidth="3"
              />
              <use href="#leaf" x="46" />
            </g>
          ))}
        </g>
        {["idli", "vada"].map((kind) => (
          <g key={kind} id={"food-" + kind}>
            <use href="#sides" />
            {[-32, 0, 32].map((x) => (
              <g key={x} transform={`translate(${x} ${x ? 9 : 31})`}>
                <circle
                  r="21"
                  stroke="#b6692638"
                  fill={kind === "idli" ? "url(#cream)" : "url(#toast)"}
                />
                {kind === "vada" && (
                  <circle
                    r="6"
                    fill="#faf3e2"
                    stroke="#ab541d"
                    strokeWidth="2"
                  />
                )}
                <use
                  href="#leaf"
                  transform="translate(-5 -10) rotate(42) scale(.6)"
                />
              </g>
            ))}
          </g>
        ))}
        <g id="food-pav">
          <use
            href="#chutney"
            transform="translate(0 -31) scale(1.65)"
            color="#be501b"
          />
          {[-23, 23].map((x) => (
            <g key={x} transform={`translate(${x} 14) rotate(${x / 2})`}>
              <rect
                x="-22"
                y="-15"
                width="44"
                height="46"
                rx="12"
                fill="#b26324"
              />
              <rect
                x="-23"
                y="-11"
                width="46"
                height="35"
                rx="9"
                fill="#578733"
              />
              <rect
                x="-21"
                y="-19"
                width="42"
                height="40"
                rx="13"
                fill="url(#toast)"
              />
              <use href="#grain" />
            </g>
          ))}
        </g>
        <g id="food-noodles">
          <circle r="55" fill="#a64717" />
          {angles.map((a) => (
            <path
              key={a}
              transform={`rotate(${a})`}
              fill="none"
              stroke="#ffcb5a"
              strokeWidth="3"
              d="M-42-22C-12-59 42-2 28 19S-4-13-10-5S38 26 15 37S-39 9-43 15"
            />
          ))}
          <use href="#garnish" />
        </g>
        <g id="upma-speck">
          <circle r="2.4" fill="#e9bd72" />
          <circle cx="3" cy="-3" r="1.8" fill="#fff7cf" />
        </g>
        <g id="food-upma">
          <ellipse cy="5" rx="50" ry="48" fill="#c99855" />
          <circle r="49" fill="url(#cream)" />
          <Scatter kind="upma-speck" count={135} radius={45} />
          {Array.from({ length: 12 }, (_, i) => (
            <g
              key={i}
              transform={`rotate(${i * 137.5}) translate(${13 + i * 2.5} 0)`}
            >
              <circle r="4" fill="#799535" />
              <rect y="6" x="-6" width="7" height="6" rx="1" fill="#d56c28" />
              <circle cx="-8" cy="-4" r="1.8" fill="#564029" />
            </g>
          ))}
          <use href="#garnish" />
        </g>
        {["rice", "biryani", "bread"].map((kind) => (
          <g key={kind} id={"food-" + kind}>
            <circle
              r="55"
              fill={kind === "rice" ? "url(#cream)" : "url(#saffron)"}
            />
            <Scatter
              kind="grain"
              count={kind === "bread" ? 44 : 180}
              radius={51}
            />
            <use href="#garnish" />
            {kind === "bread" && (
              <rect
                x="-10"
                y="-10"
                width="20"
                height="20"
                rx="3"
                fill="#fff2a4"
              />
            )}
            {kind === "biryani" && (
              <use href="#chutney" x="36" y="-36" color="#fff9ea" />
            )}
          </g>
        ))}
        <g id="food-thali">
          <circle r="32" fill="url(#saffron)" />
          <Scatter kind="grain" count={45} radius={27} />
          {angles.map((a, i) => (
            <use
              key={a}
              transform={`rotate(${a}) translate(46 0)`}
              href="#chutney"
              color={["#af4620", "#ffda67", "#799633", "#f7ebc5"][i % 4]}
            />
          ))}
        </g>
        <g id="food-salad">
          <circle r="55" fill="#9abd54" />
          <Scatter kind="leaf" count={55} />
          <Scatter kind="grain" count={32} />
          {angles.map((a) => (
            <circle
              key={a}
              transform={`rotate(${a}) translate(${a % 2 ? 25 : 43} 0)`}
              r="7"
              fill="url(#sauce)"
            />
          ))}
        </g>
        <g id="food-brownie">
          {[-20, 14].map((x) => (
            <g key={x} transform={`translate(${x} ${x / 2}) rotate(${x})`}>
              <rect
                x="-27"
                y="-24"
                width="54"
                height="55"
                rx="4"
                fill="#422015"
              />
              <rect
                x="-27"
                y="-28"
                width="54"
                height="54"
                rx="4"
                fill="#753923"
              />
              <path
                d="M-24-19L19-21L-19-6L20-6L-16 10L19 8L-7 19"
                fill="none"
                stroke="#401b12"
                strokeWidth="4"
              />
            </g>
          ))}
        </g>
        {["gulab", "sweet", "puri"].map((kind) => (
          <g key={kind} id={"food-" + kind}>
            <circle r="56" fill={kind === "sweet" ? "#ffe398" : "#efba65"} />
            {angles.map((a) => (
              <g key={a} transform={`rotate(${a}) translate(38 0)`}>
                <circle
                  r="14"
                  fill={
                    kind === "gulab"
                      ? "url(#syrup)"
                      : kind === "puri"
                        ? "url(#toast)"
                        : "url(#cream)"
                  }
                />
                {kind === "puri" ? (
                  <circle r="6" fill="#6d5026" />
                ) : (
                  <use href="#grain" y="-5" />
                )}
              </g>
            ))}
            <use
              href="#chutney"
              color={kind === "puri" ? "#739646" : "#fff4ce"}
            />
          </g>
        ))}
        {["paneer", "curry", "stew"].map((kind) => (
          <g key={kind} id={"food-" + kind}>
            <circle
              r="55"
              fill={kind === "stew" ? "url(#syrup)" : "url(#sauce)"}
            />
            <ellipse
              rx="40"
              ry="32"
              transform="rotate(-35)"
              stroke="#ffe8ae"
              strokeWidth="2"
              fill="none"
            />
            {angles.map((a) => (
              <rect
                key={a}
                transform={`rotate(${a}) translate(${a % 2 ? 25 : 42} 0) rotate(25)`}
                x="-9"
                y="-9"
                width="19"
                height="19"
                rx={kind === "paneer" ? 3 : 9}
                fill={kind === "paneer" ? "url(#cream)" : "url(#toast)"}
                stroke="#994328"
              />
            ))}
            <use href="#garnish" />
          </g>
        ))}
      </defs>
    </svg>
  );
});
