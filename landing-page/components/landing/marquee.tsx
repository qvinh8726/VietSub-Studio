import type { MarqueeItem } from "./data";

function Item({ item }: { item: MarqueeItem }) {
  return (
    <li className={`mq-item ${item.note ? "is-muted" : ""}`}>
      {item.han ? (
        <span className="mq-han" lang="zh-CN">
          {item.han}
        </span>
      ) : null}
      <span>{item.label}</span>
      {item.note ? <span className="mq-note">{item.note}</span> : null}
    </li>
  );
}

/**
 * Static, grouped ecosystem layout replacing the auto-scrolling marquee
 * so every supported platform and v3 technology is readable at rest.
 */
export function Marquee({
  platforms,
  tech,
}: {
  platforms: MarqueeItem[];
  tech: MarqueeItem[];
}) {
  return (
    <div className="wrap ecosystem-groups">
      <div className="ecosystem-group">
        <h3 className="ecosystem-group-title">Nguồn video &amp; kênh xuất bản</h3>
        <ul
          className="ecosystem-list ecosystem-platforms"
          aria-label="Nguồn video và kênh xuất bản; Kuaishou chỉ là nguồn"
        >
          {platforms.map((item) => (
            <Item key={item.label} item={item} />
          ))}
        </ul>
      </div>
      <div className="ecosystem-group">
        <h3 className="ecosystem-group-title">Công nghệ &amp; kiến trúc v3</h3>
        <ul
          className="ecosystem-list ecosystem-tech"
          aria-label="Công nghệ và chuẩn"
        >
          {tech.map((item) => (
            <Item key={item.label} item={item} />
          ))}
        </ul>
      </div>
    </div>
  );
}
