/** File paths wrap after slashes so a long name does not split mid-token. */
export function PathText({ value, className = '' }: { value: string; className?: string }) {
  const parts = value.split('/')
  return (
    <span className={`break-words ${className}`.trim()}>
      {parts.map((part, i) => (
        <span key={`${part}-${i}`}>
          {i > 0 ? '/' : ''}
          {part}
          {i < parts.length - 1 ? <wbr /> : null}
        </span>
      ))}
    </span>
  )
}
