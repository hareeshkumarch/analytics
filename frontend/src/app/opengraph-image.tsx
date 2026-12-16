import { ImageResponse } from "next/og";

export const alt = "Stitch: ask your data, check every number";
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";

const rows = [
  ["orders", "00101", "1,000"],
  ["orders", "00102", "2,000"],
  ["orders", "00103", "3,000"],
  ["orders", "00104", "500"],
  ["refunds", "REF-001", "−500"],
  ["refunds", "REF-002", "−3,000"],
];

export default function OpengraphImage() {
  return new ImageResponse(
    (
      <div style={{ display: "flex", width: "100%", height: "100%", background: "#FFFFFF", padding: 72, gap: 56, alignItems: "center" }}>
        <div style={{ display: "flex", flexDirection: "column", flex: 1 }}>
          <div style={{ display: "flex", fontSize: 30, fontWeight: 600, color: "#111827" }}>Stitch</div>
          <div style={{ display: "flex", flexDirection: "column", marginTop: 40, fontSize: 76, fontWeight: 700, letterSpacing: -3, lineHeight: 1.02 }}>
            <span style={{ color: "#111827" }}>Ask your data.</span>
            <span style={{ color: "#6B7280" }}>Check every number.</span>
          </div>
          <div style={{ display: "flex", marginTop: 32, fontSize: 28, color: "#4B5563", lineHeight: 1.4 }}>
            Every figure links to the rows it came from.
          </div>
        </div>
        <div style={{ display: "flex", flexDirection: "column", width: 400, background: "#FFFFFF", border: "1px solid #E5E7EB", borderRadius: 4, padding: 32 }}>
          <div style={{ display: "flex", fontSize: 20, color: "#6B7280" }}>Net sales in October, INR</div>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginTop: 8 }}>
            <span style={{ fontSize: 64, fontWeight: 700, color: "#111827", letterSpacing: -2 }}>3,000</span>
            <span style={{ display: "flex", fontSize: 18, color: "#006C10", background: "#ECF7EC", border: "1px solid #B3D9B7", borderRadius: 2, padding: "4px 10px", textTransform: "uppercase", letterSpacing: 1 }}>Verified</span>
          </div>
          <div style={{ display: "flex", flexDirection: "column", marginTop: 24, borderTop: "1px solid #E5E7EB", paddingTop: 16 }}>
            {rows.map(([table, id, amount]) => (
              <div key={id} style={{ display: "flex", justifyContent: "space-between", fontSize: 18, color: "#4B5563", padding: "5px 0" }}>
                <span style={{ width: 100, color: "#6B7280" }}>{table}</span>
                <span style={{ flex: 1, color: "#111827" }}>{id}</span>
                <span style={{ color: "#111827" }}>{amount}</span>
              </div>
            ))}
          </div>
        </div>
      </div>
    ),
    size,
  );
}
