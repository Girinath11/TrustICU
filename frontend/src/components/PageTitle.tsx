import type { ReactNode } from "react";
import Icon from "./Icon";

export default function PageTitle({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="page-title">
      <h1>{title}</h1>
      <div className="page-title-right">
        {children}
        <div className="breadcrumb">
          <Icon name="home" size={15} />
          <span>Home</span>
          <Icon name="chevron" size={13} />
          <strong>{title}</strong>
        </div>
      </div>
    </div>
  );
}
