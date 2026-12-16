import type { NextConfig } from "next";

const apiProxyOrigin = process.env.API_PROXY_ORIGIN;

const nextConfig: NextConfig = {
  reactStrictMode: true,
  // The floating dev badge sits on top of the sidebar's Collapse button.
  devIndicators: false,
  // The /api rewrite forwards at most this much of a request body; the default 10 MB breaks uploads up to the API's 40 MB cap.
  experimental: { middlewareClientMaxBodySize: "64mb" },
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Frame-Options", value: "DENY" },
          { key: "Content-Security-Policy", value: "frame-ancestors 'none'" },
        ],
      },
    ];
  },
  async rewrites() {
    return apiProxyOrigin ? [{ source: "/api/:path*", destination: `${apiProxyOrigin}/api/:path*` }] : [];
  },
};

export default nextConfig;
