-- Chỉ cấp quyền cho các bảng nghiệp vụ, giữ lịch sử Flyway riêng cho migrator.
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE
    public.users, public.refresh_tokens, public.diagrams,
    public.diagram_shares, public.diagram_versions
TO diagramio_app;
