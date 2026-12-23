import type { NextConfig } from "next";

const apiProxyOrigin = process.env.API_PROXY_ORIGIN;

const nextConfig: NextConfig = {
  reactStrictMode: true,
  devIndicators: false,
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
