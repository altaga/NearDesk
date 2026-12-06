/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  // The repo has its own agent contract (/AGENTS.md); stop `next dev` from writing another one here.
  agentRules: false,
};

export default nextConfig;
