import React from "react";

const View: React.FC = () => <>
  <defs>
    <linearGradient id="dks-sky" x2="0" y2="1">
      <stop stopColor="#142945" /><stop offset=".3" stopColor="#3f5782" /><stop offset=".55" stopColor="#a17b99" />
      <stop offset=".8" stopColor="#fe9781" /><stop offset="1" stopColor="#fdd093" />
    </linearGradient>
    <linearGradient id="dks-lake" x2="0" y2="1">
      <stop stopColor="#f1a381" /><stop offset=".4" stopColor="#906883" /><stop offset="1" stopColor="#102643" />
    </linearGradient>
    <linearGradient id="dks-shell" x2=".1" y2="1">
      <stop stopColor="#36485e" /><stop offset=".45" stopColor="#1a293b" /><stop offset="1" stopColor="#101928" />
    </linearGradient>
  </defs>
  <path fill="url(#dks-sky)" d="M0 0h236v92H0z" />
  <circle cx="126" cy="58" r="17" fill="#ffedb4" />
  <path fill="#b36a72" d="M0 56l22-9 19 13 24-17 27 19 25 8 24-9 26 6 25-18 22 10 22-8v43H0z" />
  <path fill="#765171" d="M0 72l28-13 24 11 26-7 29 17 31 1 28-13 32 6 38-21v41H0z" />
  <path fill="url(#dks-lake)" d="M0 91h236v57H0z" />
  <path stroke="#ffd391" strokeWidth="1.4" opacity=".7" d="M106 95h40m-32 5h25m-33 6h38m-26 7h20m-26 8h31" />
  <path fill="#282f51" d="M0 74l68 18H0zm236-8l-82 26h82z" />
  <path fill="#0b182b" d="M0 104l7-26 6 17 7-29 8 33 7-15 8 25 9-9 9 19 26 10 38 6 36-3 26-12 8-22 6 14 8-32 9 28 6-17 12 38v23H0z" />
</>;

/** Decorative only. Handhelds get a console, everything else a monitor. */
export const DeviceArt: React.FC<{ handheld: boolean }> = ({ handheld }) => handheld ? (
  <svg className="dks-art" viewBox="0 0 450 262" aria-hidden="true">
    <g transform="translate(12 44) rotate(-7 212 88)">
      <path fill="#0b1421" d="M15 21Q16 2 44 3H390Q414 3 413 22Z" />
      <rect y="6" width="430" height="168" rx="43" fill="url(#dks-shell)" stroke="#607d98" strokeWidth="1.5" />
      <rect x="85" y="7" width="260" height="166" rx="5" fill="#0a101c" />
      <svg x="97" y="16" width="236" height="148"><View /></svg>
      <g fill="#202737" stroke="#5a6d80" strokeWidth="2">
        <circle cx="58" cy="56" r="18" /><circle cx="372" cy="56" r="18" />
        <rect x="32" y="89" width="43" height="42" rx="6" /><rect x="355" y="89" width="43" height="42" rx="6" />
      </g>
      <g fill="#0b1321" stroke="#526173">
        <path d="M19 27h11v10h10v11H30v10H19V48H9V37h10z" />
        <circle cx="405" cy="27" r="7.7" /><circle cx="405" cy="56" r="7.7" />
        <circle cx="391" cy="41.5" r="7.7" /><circle cx="419" cy="41.5" r="7.7" />
      </g>
    </g>
  </svg>
) : (
  <svg className="dks-art" viewBox="0 0 290 230" aria-hidden="true">
    <path fill="#1a293b" stroke="#607d98" d="M122 178h46l8 34h-62zM92 212h106v8H92z" />
    <rect x="12" y="12" width="266" height="172" rx="9" fill="url(#dks-shell)" stroke="#607d98" strokeWidth="1.5" />
    <svg x="27" y="24" width="236" height="148"><View /></svg>
  </svg>
);
