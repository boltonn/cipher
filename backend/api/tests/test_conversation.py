from datetime import UTC, datetime

from cipher.api.routes.files import link_conversation
from cipher.schemas.content.email import ConversationEmail, ConversationEmailText

FORWARD = "greg do u know what happened? T F Wexley CPCU"
REPLY = (
    "yah i dared them that they wouldnt steal something from wawa so they did.\n\n"
    "--- On Mon, 5/3/10, T F wexley CPCU <tfwexley@yahoo.com> wrote:\n\n"
    f"{FORWARD}\n"
)
REPLY_TO_REPLY = (
    "Cool thxs do u think we need to have mom attend?\n\n"
    "From: Greg Wexley [mailto:wexley213@yahoo.com]\nSent: Tuesday, May 04, 2010 2:10 PM\n"
    "Subject: Re: Fw: PARENT MEETING\n\n"
    "yah i dared them that they wouldnt steal something from wawa so they did.\n"
)
UNRELATED = "Totally different topic about the parent meeting snacks rota for next season."


def _email(file_id: str, title: str, day: int, sender: str) -> ConversationEmail:
    return ConversationEmail(
        file_id=file_id, title=title, from_address=sender, date_sent=datetime(2010, 5, day, tzinfo=UTC)
    )


def test_quoted_text_links_a_chain_the_headers_split():
    """The forward + reply (one header conversation) pull in the reply-to-reply that quotes them, not the bystander."""
    members = [
        ConversationEmailText(email=_email("forward", "Fw: PARENT MEETING", 3, "tfwexley@yahoo.com"), text=FORWARD),
        ConversationEmailText(email=_email("reply", "Re: Fw: PARENT MEETING", 4, "wexley213@yahoo.com"), text=REPLY),
    ]
    candidates = [
        ConversationEmailText(
            email=_email("reply-2", "RE: Fw: PARENT MEETING", 5, "tfwexley@northpointagency.com"), text=REPLY_TO_REPLY
        ),
        ConversationEmailText(email=_email("bystander", "Re: Parent meeting", 6, "tfwexley@yahoo.com"), text=UNRELATED),
    ]
    emails, is_linked = link_conversation(members=members, candidates=candidates, title="Re: Fw: PARENT MEETING")
    assert [email.file_id for email in emails] == ["forward", "reply", "reply-2"]
    assert is_linked
    assert emails[1].preview.startswith("yah i dared them") and "wrote" not in emails[1].preview


def test_same_subject_without_quotes_stays_apart():
    """Two "Weekly report" emails share a subject but neither quotes the other: no link."""
    members = [
        ConversationEmailText(
            email=_email("week-1", "Re: Weekly report", 3, "a@x.com"), text="Numbers for week one are attached."
        )
    ]
    candidates = [
        ConversationEmailText(
            email=_email("week-2", "Re: Weekly report", 10, "a@x.com"), text="Numbers for week two are attached."
        )
    ]
    emails, is_linked = link_conversation(members=members, candidates=candidates, title="Re: Weekly report")
    assert [email.file_id for email in emails] == ["week-1"]
    assert not is_linked
