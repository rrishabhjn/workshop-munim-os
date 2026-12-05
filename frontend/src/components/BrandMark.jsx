import tfcMonogramUrl from "../assets/brand/tfc-favicon-monogram.svg";
import tfcHorizontalIvoryUrl from "../assets/brand/tfc-horizontal-ivory.svg";
import tfcHorizontalOxbloodUrl from "../assets/brand/tfc-horizontal-oxblood.svg";
import tfcV10cIvoryUrl from "../assets/brand/tfc-v10c-ivory.svg";
import tfcV10cOxbloodUrl from "../assets/brand/tfc-v10c-oxblood.svg";

export default function BrandMark({
  variant = "v10c-oxblood",
  className = "",
  alt = "The Furniture Company",
}) {
  if (variant === "header") {
    return (
      <span className={`inline-flex items-center shrink-0 rounded-none ${className}`}>
        <img
          src={tfcMonogramUrl}
          alt={alt}
          className="h-9 w-9 sm:hidden rounded-none select-none shrink-0"
        />
        <img
          src={tfcHorizontalIvoryUrl}
          alt={alt}
          className="hidden sm:block h-3.5 w-auto min-w-[160px] rounded-none select-none shrink-0"
        />
      </span>
    );
  }

  const srcMap = {
    "v10c-ivory": tfcV10cIvoryUrl,
    "v10c-oxblood": tfcV10cOxbloodUrl,
    "horizontal-ivory": tfcHorizontalIvoryUrl,
    "horizontal-oxblood": tfcHorizontalOxbloodUrl,
    monogram: tfcMonogramUrl,
  };

  return (
    <img
      src={srcMap[variant] || tfcV10cOxbloodUrl}
      alt={alt}
      className={`rounded-none select-none ${className}`}
    />
  );
}
