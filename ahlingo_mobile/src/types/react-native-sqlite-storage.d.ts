// Type declarations for react-native-sqlite-storage
declare module 'react-native-sqlite-storage' {
  // SQLite bind parameters can only ever be a string, a number, or null -
  // there is no boolean/Date/object binding support, so callers normalize
  // those (e.g. `isCorrect ? 1 : 0`) before reaching `executeSql`.
  export type SQLiteParam = string | number | null;

  // `rows` on a ResultSet - a list-like object, not a real array (hence
  // `.item(i)` instead of indexing). The row shape itself varies per query,
  // so `item`/`raw` stay loosely typed and callers narrow via generics
  // (see `rowsToArray<T>`/`getSingleRow<T>` in `databaseUtils.ts`).
  export interface ResultSetRowList {
    length: number;
    item(index: number): any;
    raw(): any[];
  }

  export interface Transaction {
    executeSql(
      statement: string,
      params?: SQLiteParam[],
      success?: (tx: Transaction, results: ResultSet) => void,
      error?: (tx: Transaction, error: any) => void
    ): void;
  }

  export interface ResultSet {
    insertId: number;
    rowsAffected: number;
    rows: ResultSetRowList;
  }

  export interface Database {
    transaction(
      fn: (tx: Transaction) => void,
      error?: (error: any) => void,
      success?: () => void
    ): void;
    readTransaction(
      fn: (tx: Transaction) => void,
      error?: (error: any) => void,
      success?: () => void
    ): void;
    close(success?: () => void, error?: (error: any) => void): Promise<void>;
    executeSql(
      statement: string,
      params?: SQLiteParam[],
      success?: (results: ResultSet) => void,
      error?: (error: any) => void
    ): Promise<ResultSet[]>;
  }

  export interface SQLitePluginStatic {
    DEBUG(enabled: boolean): void;
    enablePromise(enabled: boolean): void;
    openDatabase(
      options: {
        name: string;
        location?: string;
        createFromLocation?: string;
        createFromResource?: string;
      },
      success?: (db: Database) => void,
      error?: (error: any) => void
    ): Promise<Database>;
    deleteDatabase(
      options: { name: string; location?: string },
      success?: () => void,
      error?: (error: any) => void
    ): void;
  }

  const SQLite: SQLitePluginStatic;
  export default SQLite;
  export { Database as SQLiteDatabase, Transaction, ResultSet };
}
