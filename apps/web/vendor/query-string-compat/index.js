// query-string 7 depends on the vulnerable `decode-uri-component`. Version 10 dropped it but only has a
// default export, while @meteorwallet/sdk does `import { stringify } from "query-string"`.
import queryString from "query-string-upstream";

export const { stringify } = queryString;
export default queryString;
