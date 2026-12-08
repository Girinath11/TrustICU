/** A looping ECG trace, used as a decorative accent. */
export default function Ecg({ className = "" }: { className?: string }) {
  return (
    <svg className={`ecg ${className}`} viewBox="0 0 200 26" preserveAspectRatio="none" aria-hidden>
      <path d="M0 15 H40 L46 13 L50 15 H62 L66 4 L71 24 L75 15 H90 L96 11 L104 15 H140 L146 13 L150 15 H162 L166 4 L171 24 L175 15 H200" />
    </svg>
  );
}
