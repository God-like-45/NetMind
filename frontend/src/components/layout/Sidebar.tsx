"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { 
  LayoutDashboard, Server, Share2, AlertTriangle, Search, 
  Brain, FileText, Activity, ServerCrash, Shield, 
  Settings, LogOut 
} from "lucide-react";

export function Sidebar() {
  const pathname = usePathname();

  const primaryLinks = [
    { name: "Dashboard", href: "/dashboard", icon: LayoutDashboard },
    { name: "Devices", href: "/devices", icon: Server },
    { name: "Topology", href: "/topology", icon: Share2 },
    { name: "Incidents", href: "/incidents", icon: AlertTriangle },
  ];

  const intelligenceLinks = [
    { name: "Predictions", href: "/predictions", icon: Brain },
    { name: "Knowledge Base", href: "/knowledge", icon: FileText },
    { name: "Model Health", href: "/model-health", icon: Activity },
  ];

  const systemLinks = [
    { name: "System Health", href: "/system-health", icon: ServerCrash },
    { name: "Audit Logs", href: "/audit", icon: Shield },
    { name: "Settings", href: "/settings", icon: Settings },
  ];

  const NavGroup = ({ title, links }: { title: string, links: any[] }) => (
    <div className="mb-4">
      <h3 className="sidebar-section-label">
        {title}
      </h3>
      <div className="space-y-1">
        {links.map((link) => {
          const Icon = link.icon;
          const isActive = pathname === link.href || pathname.startsWith(link.href + "/");
          return (
            <Link
              key={link.name}
              href={link.href}
              className={`sidebar-link ${isActive ? "active" : ""}`}
            >
              <Icon className="mr-3 h-4 w-4" />
              <span>{link.name}</span>
            </Link>
          );
        })}
      </div>
    </div>
  );

  return (
    <div className="sidebar">
      <div className="sidebar-header flex items-center">
        <div className="w-8 h-8 bg-blue-600 rounded flex items-center justify-center font-bold text-white shadow-sm mr-3">
          NM
        </div>
        <Link href="/" className="sidebar-brand">
          <div>
            <h1 className="text-lg font-bold text-white tracking-tight leading-tight">NetMind</h1>
            <p className="sidebar-version">v1.2.0-Enterprise</p>
          </div>
        </Link>
      </div>
      
      <div className="sidebar-nav">
        <NavGroup title="Operations" links={primaryLinks} />
        <NavGroup title="Intelligence" links={intelligenceLinks} />
        <NavGroup title="Administration" links={systemLinks} />
      </div>

      <div className="p-4 border-t border-[#1f2d45]">
        <div className="flex items-center text-sm font-medium text-gray-300 px-2 py-2 mb-2">
          <div className="w-8 h-8 bg-gray-800 rounded-full flex items-center justify-center text-gray-300 font-bold mr-3">
            A
          </div>
          <div className="flex-1 truncate">
            <p className="truncate text-sm font-semibold text-white">Admin User</p>
            <p className="text-xs text-gray-400 font-normal">admin@netmind.local</p>
          </div>
        </div>
        <Link
          href="/login"
          className="sidebar-link hover:text-red-400"
        >
          <LogOut className="mr-3 h-4 w-4" />
          <span>Sign Out</span>
        </Link>
      </div>
    </div>
  );
}
