import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "金属行情决策台",
  description: "基于公开交易所数据的金属行情与产业链信息看板",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="zh-CN"><body>{children}</body></html>;
}
