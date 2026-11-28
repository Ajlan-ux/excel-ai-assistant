import {
  ArrowRight, BarChart3, Bot, Brush, Database, Files, FolderOpen, LayoutDashboard, PanelLeftClose, PanelLeftOpen, Settings,
  GitCompareArrows, FileText, Clock3,
} from "lucide-react";

const items = [
  ["Dashboard", LayoutDashboard], ["My Workbooks", Files], ["Recent Files", Clock3], ["File Management", FolderOpen],
  ["Data Cleaning", Brush], ["AI Assistant", Bot], ["Charts & Analytics", BarChart3],
  ["Compare Workbooks", GitCompareArrows], ["Reports", FileText], ["Settings", Settings],
] as const;

export default function Sidebar({ active, onNavigate, collapsed, onToggleCollapse }: {
  active: string;
  onNavigate: (name: string) => void;
  collapsed: boolean;
  onToggleCollapse: () => void;
}) {
  return (
    <aside className={collapsed ? "sidebar collapsed" : "sidebar"}>
      <div className="brand">
        <Database size={22} aria-hidden="true" />
        <span>Excel AI</span>
        <button className="sidebar-toggle" type="button" onClick={onToggleCollapse}
          aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          title={collapsed ? "Expand sidebar" : "Collapse sidebar"}>
          {collapsed ? <PanelLeftOpen size={17} /> : <PanelLeftClose size={17} />}
        </button>
      </div>
      <nav aria-label="Main navigation">
        {items.map(([name, Icon]) => (
          <button key={name} type="button" className={active === name ? "nav-item active" : "nav-item"}
            aria-current={active === name ? "page" : undefined} aria-label={name} title={collapsed ? name : undefined}
            onClick={() => onNavigate(name)}>
            <Icon size={18} aria-hidden="true" /><span>{name}</span><ArrowRight className="nav-arrow" size={14} aria-hidden="true" />
          </button>
        ))}
      </nav>
      <div className="sidebar-workspace">
        <span className="workspace-mark"><Database size={15} aria-hidden="true" /></span>
        <span><strong>Workspace</strong><small>Excel AI Assistant</small></span>
      </div>
    </aside>
  );
}
