package com.diagramio.domain.access;

import static org.assertj.core.api.Assertions.assertThat;

import com.diagramio.domain.diagram.Diagram;
import com.diagramio.domain.diagram.DiagramData;
import com.diagramio.domain.diagram.DiagramType;
import java.util.UUID;
import org.junit.jupiter.api.Test;

class CallerTest {

    private final UUID ownerId = UUID.randomUUID();
    private final Diagram diagram = new Diagram(UUID.randomUUID(), "ERD", DiagramType.ERD, DiagramData.fromStorage("{}"), 1, false, ownerId,
            null, null, null);

    @Test
    void ownerCanEditAndViewHistory() {
        Caller owner = Caller.user(ownerId);
        assertThat(owner.canEdit(diagram.accessInfo())).isTrue();
        assertThat(owner.canViewHistory(diagram.accessInfo())).isTrue();
    }

    @Test
    void editShareCanEditAndViewHistory() {
        Caller editor = Caller.shareToken(diagram.getId(), ShareRole.EDIT);
        assertThat(editor.canEdit(diagram.accessInfo())).isTrue();
        assertThat(editor.canViewHistory(diagram.accessInfo())).isTrue();
    }

    @Test
    void viewShareCanOnlyViewHistory() {
        Caller viewer = Caller.shareToken(diagram.getId(), ShareRole.VIEW);
        assertThat(viewer.canEdit(diagram.accessInfo())).isFalse();
        assertThat(viewer.canViewHistory(diagram.accessInfo())).isTrue();
    }

    @Test
    void shareOfAnotherDiagramGivesNoAccess() {
        Caller editor = Caller.shareToken(UUID.randomUUID(), ShareRole.EDIT);
        assertThat(editor.canEdit(diagram.accessInfo())).isFalse();
        assertThat(editor.canViewHistory(diagram.accessInfo())).isFalse();
    }

    @Test
    void strangerHasNoAccess() {
        Caller stranger = Caller.user(UUID.randomUUID());
        assertThat(stranger.canEdit(diagram.accessInfo())).isFalse();
        assertThat(stranger.canViewHistory(diagram.accessInfo())).isFalse();
    }

    @Test
    void publicDiagramDoesNotExposeHistoryToStrangers() {
        diagram.setPublic(true);
        Caller stranger = Caller.user(UUID.randomUUID());
        assertThat(stranger.canViewHistory(diagram.accessInfo())).isFalse();
        assertThat(stranger.canEdit(diagram.accessInfo())).isFalse();
    }

    @Test
    void canViewPrivateDiagramOnlyWithAccess() {
        assertThat(Caller.anonymous().canView(diagram.accessInfo())).isFalse();
        assertThat(Caller.user(UUID.randomUUID()).canView(diagram.accessInfo())).isFalse();
        assertThat(Caller.user(ownerId).canView(diagram.accessInfo())).isTrue();
        assertThat(Caller.shareToken(diagram.getId(), ShareRole.VIEW).canView(diagram.accessInfo())).isTrue();
    }

    @Test
    void anyoneCanViewPublicDiagram() {
        diagram.setPublic(true);
        assertThat(Caller.anonymous().canView(diagram.accessInfo())).isTrue();
    }

    @Test
    void ownerOpeningOwnViewLinkKeepsOwnerRights() {
        Caller ownerWithViewLink = new Caller(ownerId, diagram.getId(), ShareRole.VIEW);
        assertThat(ownerWithViewLink.canEdit(diagram.accessInfo())).isTrue();
    }
}
