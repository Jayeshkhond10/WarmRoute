export default function EmptyState({ icon: Icon, title, description, action }) {
  return (
    <div className="empty-state">
      {Icon && <Icon size={32} color="#94a3b8" style={{ margin: '0 auto' }} />}
      <h4>{title}</h4>
      {description && <p style={{ fontSize: 13, marginBottom: action ? 14 : 0 }}>{description}</p>}
      {action}
    </div>
  );
}
