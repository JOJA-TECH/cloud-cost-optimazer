/** @type {import('next').NextConfig} */
const nextConfig = {
  typescript: {
    ignoreBuildErrors: true,
  },
  images: {
    unoptimized: true,
  },
  allowedDevOrigins: ['localhost', ...(process.env.DEV_ORIGIN ? [process.env.DEV_ORIGIN] : [])],
}

export default nextConfig
