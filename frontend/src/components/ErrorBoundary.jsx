import React from 'react';

export default class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, message: '' };
  }

  static getDerivedStateFromError(error) {
    return { hasError: true, message: error?.message || 'Unexpected rendering error' };
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="login-page">
          <div className="login-card">
            <h2 style={{ marginBottom: 8 }}>Something went wrong</h2>
            <p style={{ color: '#475569', marginBottom: 16 }}>{this.state.message}</p>
            <button className="btn btn-primary" onClick={() => window.location.reload()}>
              Reload WarmRoute
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
