/**
 * Shared accessible form field wrapper with label, required marker, hint, and error text.
 */
export default function Field({
  label,
  htmlFor = undefined,
  required = false,
  hint = null,
  error = null,
  className = "",
  children,
}) {
  return (
    <div className={`space-y-1 ${className}`}>
      {label && (
        <label
          htmlFor={htmlFor}
          className="block text-[11px] font-bold uppercase tracking-wide text-stone-600"
        >
          {label}
          {required && <span className="text-rose-600 ml-0.5">*</span>}
        </label>
      )}
      {children}
      {error ? (
        <p className="text-[11px] font-medium text-rose-700">{error}</p>
      ) : hint ? (
        <p className="text-[11px] text-stone-500">{hint}</p>
      ) : null}
    </div>
  );
}
