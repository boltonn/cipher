import { redirect } from "next/navigation";

/** Emails are files: one page for every file, with the same viewer, text and details. */
export default async function EmailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  redirect(`/files/${id}`);
}
