from cipher.schemas.content.email import MailingList, split_relayed_name


def test_groups_io_list_post():
    found = MailingList.from_headers(
        {"list-id": "<clevelandpark.groups.io>", "list-post": "<mailto:clevelandpark@groups.io>"}
    )
    assert found is not None
    assert found.address == "clevelandpark@groups.io"
    assert found.key == "clevelandpark.groups.io"


def test_google_group_from_list_id():
    found = MailingList.from_headers(
        {"list-id": "<sigtyp.googlegroups.com>", "list-post": "<https://groups.google.com/group/sigtyp/post>"}
    )
    assert found is not None and found.address == "sigtyp@googlegroups.com"


def test_mailing_list_header_and_list_id_spellings_share_a_key():
    a = MailingList.from_headers(
        {
            "list-id": "<London-Meetup-list@meetup.com>",
            "mailing-list": "list london-meetup-list@meetup.com; contact x@meetup.com",
        }
    )
    b = MailingList.from_headers(
        {"list-id": "<London-Meetup-list.meetup.com>", "mailing-list": "list london-meetup-list@meetup.com"}
    )
    assert a is not None and b is not None and a.key == b.key


def test_newsletters_are_not_lists():
    assert MailingList.from_headers({"list-id": "<5decd4281564c206ba151e102mc list>"}) is None
    assert MailingList.from_headers({"list-id": "<news.example.com>", "list-post": "NO (posting not allowed)"}) is None


def test_github_notification_threads_are_not_lists():
    """List-Post is a per-thread reply token: a notification feed, not a list people post to."""
    assert (
        MailingList.from_headers(
            {
                "list-id": "xenova/transformers.js <transformers.js.xenova.github.com>",
                "list-post": "<mailto:reply+aaa@reply.github.com>",
            }
        )
        is None
    )

def test_relayed_names():
    assert split_relayed_name("Alex Haag via FXA Sports", address="mailer@leagueapps.com") == (
        "Alex Haag",
        "FXA Sports",
    )
    assert split_relayed_name("Martin Goodson (Meetup)", address="list@email.meetup.com") == (
        "Martin Goodson",
        "Meetup",
    )
    assert split_relayed_name("Ann Lee (Legal)", address="ann@firm.com") is None
    assert split_relayed_name("Amazon Web Services (AWS)", address="aws-news@amazon.com") is None
    assert split_relayed_name("Liz Hughes (liz@gmail.com)", address="liz@gmail.com") is None
    assert split_relayed_name("Adaire (no reply)", address="noreply@activebuilding.com") is None
    assert split_relayed_name("Nick Bolton", address="nick@example.com") is None


def test_distribution_list_addresses():
    from cipher.schemas.graph.group import is_distribution_list_address

    assert is_distribution_list_address("dl-ga-all_enron_houston_employees@enron.com")
    assert is_distribution_list_address("DL_Portland@corp.com")
    assert not is_distribution_list_address("dlee@corp.com")
    assert not is_distribution_list_address("handle-dl@corp.com")
    assert not is_distribution_list_address("dl.landis@att.net")  # a person: Darl Landis
