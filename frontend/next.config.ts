import type { NextConfig } from "next";

const config: NextConfig = {
  output: "standalone", // small Docker image
  outputFileTracingRoot: __dirname,
  poweredByHeader: false,
};

export default config;
