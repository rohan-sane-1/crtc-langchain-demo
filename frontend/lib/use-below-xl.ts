"use client";

import { useEffect, useState } from "react";

/** True below the xl breakpoint (80rem), where the documents panel is a drawer. */
export function useBelowXl(): boolean {
  const [below, setBelow] = useState(false);
  useEffect(() => {
    const mq = window.matchMedia("(max-width: 79.99rem)");
    const on = () => setBelow(mq.matches);
    on();
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, []);
  return below;
}
