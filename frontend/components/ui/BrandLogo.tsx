"use client";

import { useEffect, useRef, useState } from "react";

/** Rogers wordmark. Intrinsic size 2560x449; height set by className, width follows. */
export function BrandLogo({ className = "h-5" }: { className?: string }) {
  const [failed, setFailed] = useState(false);
  const ref = useRef<HTMLImageElement>(null);

  useEffect(() => {
    const img = ref.current;
    if (img && img.complete && img.naturalWidth === 0) setFailed(true);
  }, []);

  if (failed) return <span className="text-title font-semibold text-accent">Rogers</span>;
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      ref={ref}
      src="/Rogers_logo_PNG4.png"
      alt="Rogers"
      width={2560}
      height={449}
      onError={() => setFailed(true)}
      className={`${className} w-auto`}
    />
  );
}
