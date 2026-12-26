
function hide(elementId){
    var item = document.getElementById(elementId);
    item.style.display = 'none';
}


function show(elementId){
    var item = document.getElementById(elementId);
    item.style.display = 'block';
}


function showHide(elementId)
{
    var item = document.getElementById(elementId);
    console.log(item)
    if (item) {
        if (item.style.display == 'none') {
            item.style.display = 'block';
        } else {
            item.style.display = 'none';
        }
    }
}


function showHideCredentials(favorite_id)
{
    var elementId = "credential-hint-"+favorite_id;
    showHide(elementId);
    var elementId = "credential-data-"+favorite_id;
    showHide(elementId);

}

/* A field focused as the page lands carries is-autofocused in its markup,
   which holds back the keyboard focus ring (base-forms.css). The first
   key or pointer anywhere lifts the mark from every such field, as does
   leaving the field: from then on a focus is the user's own. */
(function () {
    "use strict";

    var fields = document.querySelectorAll(".is-autofocused");
    if (!fields.length) { return; }
    function lift() {
        fields.forEach(function (field) { field.classList.remove("is-autofocused"); });
        document.removeEventListener("keydown", lift, true);
        document.removeEventListener("pointerdown", lift, true);
    }
    document.addEventListener("keydown", lift, true);
    document.addEventListener("pointerdown", lift, true);
    fields.forEach(function (field) {
        field.addEventListener("blur", function () { field.classList.remove("is-autofocused"); });
    });
})();


// Sections that share a name (<details name>, the event dialog's) open one
// at a time. Browsers do this themselves where they know the attribute;
// this is for the ones that do not. toggle does not bubble, so it is caught
// on the way down.
document.addEventListener('toggle', function(event) {
    var opened = event.target;
    if (!(opened instanceof HTMLDetailsElement) || !opened.open) return;
    var name = opened.getAttribute('name');
    if (!name) return;
    document.querySelectorAll('details[open]').forEach(function(other) {
        if (other !== opened && other.getAttribute('name') === name) other.open = false;
    });
}, true);

// A section swapped in open (data-open) arrives while the one it replaces
// is still in the page, so the browser folds it as a second open section
// of its name. Once the swap has settled it is opened again.
document.addEventListener('htmx:afterSettle', function() {
    document.querySelectorAll('details[data-open]').forEach(function(section) {
        section.removeAttribute('data-open');
        section.open = true;
    });
});
