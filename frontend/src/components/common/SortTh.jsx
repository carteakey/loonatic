import { cn } from '../../utils/format';

/**
 * Accessible sortable table header cell.
 * Follows modern-web-guidance: `<button type="button">` inside `<th scope="col">`,
 * `aria-sort` only on the active column, decorative icon driven purely by CSS.
 */
export default function SortTh({
  column,
  sort,
  onSort,
  align = 'left',
  className = '',
  style,
  children,
}) {
  const active = sort?.by === column;
  const ariaSort = active ? (sort.dir === 'asc' ? 'ascending' : 'descending') : undefined;

  return (
    <th
      scope="col"
      aria-sort={ariaSort}
      className={cn(align === 'right' && 'r', className)}
      style={style}
    >
      <button
        type="button"
        className={cn('th-sort-btn', align === 'right' && 'r')}
        aria-description="Sortable"
        onClick={() => onSort(column)}
      >
        <span>{children}</span>
        <span className="sort-glyph" aria-hidden="true" />
      </button>
    </th>
  );
}
