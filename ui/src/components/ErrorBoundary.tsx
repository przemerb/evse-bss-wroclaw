import React, { Component, ErrorInfo, ReactNode } from 'react';

interface Props {
  children: ReactNode;
  fallback?: ReactNode;
}

interface State {
  hasError: boolean;
  error: Error | null;
}

/**
 * React Error Boundary — łapie błędy renderowania w drzewie potomnym
 * i wyświetla fallback zamiast białego ekranu.
 */
class ErrorBoundary extends Component<Props, State> {
  constructor(props: Props) {
    super(props);
    this.state = { hasError: false, error: null };
  }

  static getDerivedStateFromError(error: Error): State {
    return { hasError: true, error };
  }

  componentDidCatch(error: Error, errorInfo: ErrorInfo) {
    console.error('[ErrorBoundary] Caught error:', error, errorInfo);
  }

  render() {
    if (this.state.hasError) {
      if (this.props.fallback) {
        return this.props.fallback;
      }
      return (
        <div className="flex items-center justify-center h-full p-8">
          <div className="evse-card p-6 max-w-md text-center space-y-3">
            <div className="text-3xl">⚠️</div>
            <h2 className="text-lg font-semibold text-evse-text">Coś poszło nie tak</h2>
            <p className="text-sm text-evse-text-muted">
              {this.state.error?.message || 'Nieoczekiwany błąd aplikacji.'}
            </p>
            <button
              onClick={() => this.setState({ hasError: false, error: null })}
              className="evse-btn-secondary text-xs py-1.5 px-4 mt-2"
            >
              Spróbuj ponownie
            </button>
          </div>
        </div>
      );
    }

    return this.props.children;
  }
}

export default ErrorBoundary;
