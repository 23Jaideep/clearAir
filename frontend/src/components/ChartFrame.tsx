import { useId, useState, type ReactNode } from "react";

/** Chart container: title, caption, and the table-view toggle every chart must have. */
export function ChartFrame({ title, caption, table, children }: {
  title: string; caption?: ReactNode; table: ReactNode; children: ReactNode;
}) {
  const [showTable, setShowTable] = useState(false);
  const id = useId();
  return (
    <figure className="chart" aria-labelledby={`${id}-t`}>
      <div className="chart__head">
        <h3 id={`${id}-t`} className="chart__title">{title}</h3>
        <button type="button" className="link-button" aria-pressed={showTable} onClick={() => setShowTable((v) => !v)}>
          {showTable ? "Show chart" : "Show as table"}
        </button>
      </div>
      {showTable ? <div className="chart__table">{table}</div> : children}
      {caption && <figcaption className="chart__caption">{caption}</figcaption>}
    </figure>
  );
}

