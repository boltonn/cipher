/** One file with the street map of the whole world, for a computer without internet: then no other server is asked. */
export const MAP_FILE_URL = process.env.NEXT_PUBLIC_MAP_FILE_URL;
export const HAS_OFFLINE_MAP = !!MAP_FILE_URL;
