import React from "react";

interface HisabMarkProps {
  className?: string;
}

export function HisabMark({ className = "h-7 w-7" }: HisabMarkProps) {
  return (
    <svg
      viewBox="0 0 36 36"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-hidden="true"
    >
      <rect x="2" y="4" width="24" height="28" rx="4" fill="#0F5C4D" />
      <rect x="5" y="4" width="3" height="28" fill="#0A3F35" />
      <path d="M12 12H22M12 17H20M12 22H17" stroke="#E8DFCE" strokeWidth="2" strokeLinecap="round" />
      <circle cx="26" cy="24" r="8" fill="#C25934" stroke="#FFFDF9" strokeWidth="2" />
      <path
        d="M23.2 24.2L25.1 26.1L29 22"
        stroke="#FFFDF9"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}
