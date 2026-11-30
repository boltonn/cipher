import { redirect } from "next/navigation";

/** The one graph viewer is /graph; this old per-entity page starts it from the entity. */
export default async function EntityGraphPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  redirect(`/graph?seed=${id}`);
}
