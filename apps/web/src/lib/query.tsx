import { EmptyState, ErrorState, Skeleton } from "@aurora/ui";
import type { UseQueryResult } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { errorInfo } from "./session";

/** Loading → skeleton, error → ErrorState with reference id, empty → EmptyState. */
export function Loadable<T>(props: {
  query: UseQueryResult<T>;
  children: (data: T) => ReactNode;
  isEmpty?: (data: T) => boolean;
  empty?: { title: string; body?: string; action?: ReactNode };
  lines?: number;
}) {
  const q = props.query;
  if (q.isPending) return <Skeleton lines={props.lines ?? 4} />;
  if (q.isError) {
    const { message, referenceId } = errorInfo(q.error);
    return <ErrorState message={message} referenceId={referenceId} onRetry={() => void q.refetch()} />;
  }
  if (props.isEmpty?.(q.data) && props.empty) {
    return (
      <EmptyState title={props.empty.title} action={props.empty.action}>
        {props.empty.body}
      </EmptyState>
    );
  }
  return <>{props.children(q.data)}</>;
}

export function PageTitle(props: { title: string; lead?: ReactNode; action?: ReactNode }) {
  return (
    <div className="row" style={{ justifyContent: "space-between", marginBottom: 16 }}>
      <div>
        <h1>{props.title}</h1>
        {props.lead && (
          <p className="muted" style={{ margin: 0 }}>
            {props.lead}
          </p>
        )}
      </div>
      {props.action}
    </div>
  );
}

export function useDocumentTitle(title: string): void {
  if (typeof document !== "undefined") document.title = `${title} · Aurora`;
}
