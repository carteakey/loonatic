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
      <g clipPath={`url(#${clipId})`}>
        <path
          d="M 86.9,58.2 L 89.39,44.05 L 75.71,20.36 L 50.0,11.0 L 24.29,20.36 L 10.61,44.05 L 15.36,71.0 L 36.32,88.59 L 60.8,88.59 L 60.8,82.76 L 38.44,82.76 L 20.73,67.9 L 16.71,45.13 L 28.27,25.11 L 50.0,17.2 L 71.73,25.11 L 83.29,45.13 L 80.98,58.2 Z"
          fill="var(--brass)"
        />
        <rect x="63.6" y="74.0" width="5.4" height="20" fill="var(--accent)" />
        <rect x="71.6" y="67.5" width="5.4" height="25" fill="var(--accent)" />
        <rect x="79.6" y="61.0" width="7.2" height="25" fill="var(--accent)" />
      </g>
      <path
        d="M 74.5,41.0 L 66.5,38.8 L 62.7,35.8 L 56.5,36.8 L 53.0,42.0 L 53.4,46.8 L 60.4,48.2 L 54.4,50.4 L 55.2,52.8 L 44.0,50.0 L 27.0,55.8 L 30.8,57.2 L 23.8,59.6 L 28.4,62.8 L 65.4,62.8 L 67.5,57.0 L 65.0,52.0 L 61.5,47.4 L 61.4,44.6 L 66.6,42.2 Z M 63.0,51.8 L 57.2,54.4 L 58.5,57.2 L 54.0,61.0 L 64.0,61.0 L 65.4,57.0 Z"
        fill="currentColor"
        fillRule="evenodd"
      />
    </svg>
  );
}
