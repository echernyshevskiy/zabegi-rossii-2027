/** @kind table */
import javascript

from File file
where file.getRelativePath().regexpMatch("team/apps_script/.*\\.gs")
select file.getRelativePath(), count(TopLevel top | top.getFile() = file)
