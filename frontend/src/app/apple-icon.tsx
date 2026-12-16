import { ImageResponse } from "next/og";

export const size = { width: 180, height: 180 };
export const contentType = "image/png";

export default function AppleIcon() {
  return new ImageResponse(
    (
      <div style={{ display: "flex", width: "100%", height: "100%", background: "#111827" }}>
        <svg width="180" height="180" viewBox="0 0 32 32">
          <path
            d="M21.6 10.2c-1.5-1.4-3.7-2-5.9-1.7-2.7.4-4.5 2.3-4.1 4.5.4 2.1 2.8 2.9 5.2 3.4 2.5.5 4.9 1.4 5.3 3.7.4 2.3-1.5 4.3-4.2 4.7-2.3.3-4.6-.3-6.1-1.8"
            fill="none"
            stroke="#FFFFFF"
            strokeWidth="3"
            strokeLinecap="round"
            strokeDasharray="4.2 4.82"
          />
        </svg>
      </div>
    ),
    size,
  );
}
