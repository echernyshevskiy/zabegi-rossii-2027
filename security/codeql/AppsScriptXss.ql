/**
 * @name Apps Script request data in an HTML response
 * @description Untrusted web-app parameters must not be interpreted as HTML.
 * @kind path-problem
 * @id js/apps-script-html-injection
 * @problem.severity error
 * @security-severity 7.8
 * @precision high
 * @tags security
 *       external/cwe/cwe-079
 */
import javascript

module AppsScriptConfig implements DataFlow::ConfigSig {
  predicate isSource(DataFlow::Node node) {
    exists(Function handler |
      handler.getName() = ["doGet", "doPost"] and
      node.asParameter() = handler.getParameter(0)
    )
  }

  predicate isSink(DataFlow::Node node) {
    node = DataFlow::globalVarRef("HtmlService").getAMethodCall("createHtmlOutput").getArgument(0)
  }
}

module Flow = TaintTracking::Global<AppsScriptConfig>;
import Flow::PathGraph

from Flow::PathNode source, Flow::PathNode sink
where Flow::flowPath(source, sink)
select sink.getNode(), source, sink,
  "Untrusted Apps Script request data from $@ is interpreted as HTML.",
  source.getNode(), "this request"
