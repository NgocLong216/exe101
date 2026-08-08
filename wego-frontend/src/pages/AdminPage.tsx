import { type ReactNode } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import Sidebar from "./Admin/Sidebar";
import Navbar from "./Admin/Navbar";
import Dashboard from "./Admin/Dashboard";
import Users from "./Admin/Users";
import Schedule from "./Admin/Schedule";
import Chatbot from "./Admin/Chatbot";

type Tab = "dashboard" | "users" | "schedule" | "chatbot";

const pages: Record<Tab, ReactNode> = {
  dashboard: <Dashboard />,
  users: <Users />,
  schedule: <Schedule />,
  chatbot: <Chatbot />,
};

export default function AdminLayout() {
  const location = useLocation();
  const navigate = useNavigate();
  const requestedTab = location.hash.replace("#", "") as Tab;
  const activeTab: Tab = requestedTab in pages ? requestedTab : "dashboard";

  const handleTabChange = (tab: string) => {
    if (!(tab in pages)) return;
    navigate({
      pathname: location.pathname,
      search: location.search,
      hash: `#${tab}`,
    });
  };

  return (
    <div className="flex h-screen bg-slate-50 overflow-hidden">
      {/* Sidebar */}
      <Sidebar
        activeTab={activeTab}
        onTabChange={handleTabChange}
      />

      {/* Main content */}
      <div className="flex flex-col flex-1 min-w-0 overflow-hidden">
        {/* Navbar */}
        <Navbar
          userName="Alex Rivera"
          userRole="Systems Admin"
          notificationCount={3}
        />

        {/* Page content */}
        <main className="flex-1 overflow-y-auto">
          {pages[activeTab]}
        </main>
      </div>
    </div>
  );
}
