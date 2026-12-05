import type { Metadata } from "next";
import "./globals.css";
import { PwaRegister } from "../components/PwaRegister";

export const metadata: Metadata = {
  title: "NearDesk — Remote agent desk for edge hardware",
  description:
    "Pair outbound-only boards, reach their agents through a cloud relay, and keep every risky action behind a human Approval Gate.",
  manifest: "/manifest.webmanifest",
  appleWebApp: { capable: true, title: "NearDesk", statusBarStyle: "black-translucent" },
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body className="bg-near-black text-near-textPrimary antialiased selection:bg-near-green selection:text-black">
        {children}
        <PwaRegister />
      </body>
    </html>
  );
}
