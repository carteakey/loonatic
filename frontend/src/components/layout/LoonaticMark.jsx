import { useId } from 'react';

export default function LoonaticMark({ size = 20, className = '' }) {
  const clipId = useId();
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox="0 0 100 100"
      width={size}
      height={size}
      fill="none"
      aria-hidden="true"
      className={className}
      style={{ display: 'block', flexShrink: 0 }}
    >
      <defs>
        <clipPath id={clipId}>
          <polygon points="50.0,11.0 75.71,20.36 89.39,44.05 84.64,71.0 63.68,88.59 36.32,88.59 15.36,71.0 10.61,44.05 24.29,20.36" />
        </clipPath>
      </defs>
      <g clipPath={`url(#${clipId})`} fill="var(--accent)">
        <path d="M 86.9,58.2 L 89.39,44.05 L 75.71,20.36 L 50.0,11.0 L 24.29,20.36 L 10.61,44.05 L 15.36,71.0 L 36.32,88.59 L 60.8,88.59 L 60.8,82.76 L 38.44,82.76 L 20.73,67.9 L 16.71,45.13 L 28.27,25.11 L 50.0,17.2 L 71.73,25.11 L 83.29,45.13 L 80.98,58.2 Z" />
        <rect x="63.6" y="74.0" width="5.4" height="20" />
        <rect x="71.6" y="67.5" width="5.4" height="25" />
        <rect x="79.6" y="61.0" width="7.2" height="25" />
      </g>
      <path
        d="M 24.5,41.0 L 32.5,38.8 L 36.3,35.8 L 42.5,36.8 L 46.0,42.0 L 45.6,46.8 L 38.6,48.2 L 44.6,50.4 L 43.8,52.8 L 55.0,50.0 L 72.0,55.8 L 68.2,57.2 L 75.2,59.6 L 70.6,62.8 L 33.6,62.8 L 31.5,57.0 L 34.0,52.0 L 37.5,47.4 L 37.6,44.6 L 32.4,42.2 Z M 36.0,51.8 L 41.8,54.4 L 40.5,57.2 L 45.0,61.0 L 35.0,61.0 L 33.6,57.0 Z"
        fill="currentColor"
        fillRule="evenodd"
      />
    </svg>
  );
}
